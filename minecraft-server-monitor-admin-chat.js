// Minecraft Server Monitor private chat bridge



// Install in kubejs/server_scripts with Minecraft Server Monitor running beside server.properties.



var monitorInbox = 'kubejs/minecraft-server-monitor-inbox.json'



var monitorOutbox = 'kubejs/minecraft-server-monitor-outbox.json'



var monitorBlocked = 'kubejs/minecraft-server-monitor-blocked.json'



var monitorMention = /^(?:@\uad00\ub9ac\uc790|@administrator)(?=\s|$)\s*/i



var monitorState = {



  session: Date.now().toString(36) + Math.random().toString(36).slice(2),



  messages: [],



  ack: null



}



var monitorSeq = 0



var monitorTicks = 0



var monitorLastCall = {}







function monitorPublish() {



  JsonIO.write(monitorInbox, JsonIO.parseRaw(JSON.stringify(monitorState)))



}







ServerEvents.loaded(() => monitorPublish())







function monitorReceive(player, name, body) {

  var uuid = player.getUuid()

  if (!/^[A-Za-z0-9_]{1,16}$/.test(name) ||

      !/^[0-9a-f-]{36}$/.test(uuid)) throw new Error('Invalid player identity')

  var raw = JsonIO.readJson(monitorBlocked)

  var blocked = raw == null ? {} : JSON.parse(JsonIO.toString(raw))

  if (blocked[uuid]) return

  var now = Date.now()

  if (now - (monitorLastCall[uuid] || 0) < 3000) return

  monitorLastCall[uuid] = now

  monitorState.messages.push({seq: ++monitorSeq, player: name, uuid: String(uuid), body: body})

  if (monitorState.messages.length > 48) monitorState.messages.shift()

  monitorPublish()

  player.sendSystemMessage(Text.of('[Minecraft Server Monitor] Private message delivered to the admin inbox.'))

}



PlayerEvents.chat(event => {

  var message = String(event.getMessage()).trim()

  var prefix = message.match(monitorMention)

  if (!prefix) return

  try {

    monitorReceive(event.getEntity(), String(event.getUsername()),

                   message.slice(prefix[0].length).slice(0, 256))

  } catch (_) {

    console.warn('[Minecraft Server Monitor] Could not record a private request.')

    try { event.getEntity().sendSystemMessage(Text.of('[Minecraft Server Monitor] The admin inbox is unavailable.')) } catch (_) {}

  }

  event.cancel()

})



ServerEvents.tick(event => {



  if (++monitorTicks % 20 !== 0) return



  try {



    if (monitorTicks % 200 === 0) monitorPublish()



    var raw = JsonIO.readJson(monitorOutbox)



    if (raw == null) return



    var request = JSON.parse(JsonIO.toString(raw))



    if (!request || request.session !== monitorState.session ||



        typeof request.id !== 'string' || !/^[0-9a-f]{32}$/.test(request.id) ||



        (monitorState.ack && request.id === monitorState.ack.id) ||



        typeof request.body !== 'string' || !request.body.trim()) return



    var text = '[Admin] ' + request.body.slice(0, 256)



    var players = event.server.getPlayerList()



    var delivered = false



    if (request.kind === 'public') {



      players.broadcastSystemMessage(Text.of(text), false)



      delivered = true



    } else if ((request.kind === 'private' || request.kind === 'direct') &&



               typeof request.player === 'string' && /^[A-Za-z0-9_]{1,16}$/.test(request.player)) {



      var player = players.getPlayerByName(request.player)



      var targetId = player == null ? null : String(player.getUuid())
      delivered = targetId != null && (request.kind === 'direct' || targetId === request.uuid)



      if (delivered) player.tell(text)



    } else {



      return



    }



    monitorState.ack = {id: request.id, delivered: delivered, uuid: delivered ? (targetId || null) : null}



    monitorPublish()



  } catch (_) {



    // A partial file read can be retried on the next tick.



  }



})



