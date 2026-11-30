// Skyrail Monitor private chat bridge



// Install in kubejs/server_scripts with Skyrail Monitor running beside server.properties.



var skyrailInbox = 'kubejs/skyrail-inbox.json'



var skyrailOutbox = 'kubejs/skyrail-outbox.json'



var skyrailBlocked = 'kubejs/skyrail-blocked.json'



var skyrailMention = /^(?:@\uad00\ub9ac\uc790|@administrator)(?=\s|$)\s*/i



var skyrailState = {



  session: Date.now().toString(36) + Math.random().toString(36).slice(2),



  messages: [],



  ack: null



}



var skyrailSeq = 0



var skyrailTicks = 0



var skyrailLastCall = {}







function skyrailPublish() {



  JsonIO.write(skyrailInbox, JsonIO.parseRaw(JSON.stringify(skyrailState)))



}







ServerEvents.loaded(() => skyrailPublish())







function skyrailReceive(player, name, body) {

  var uuid = player.getUuid()

  if (!/^[A-Za-z0-9_]{1,16}$/.test(name) ||

      !/^[0-9a-f-]{36}$/.test(uuid)) throw new Error('Invalid player identity')

  var raw = JsonIO.readJson(skyrailBlocked)

  var blocked = raw == null ? {} : JSON.parse(JsonIO.toString(raw))

  if (blocked[uuid]) return

  var now = Date.now()

  if (now - (skyrailLastCall[uuid] || 0) < 3000) return

  skyrailLastCall[uuid] = now

  skyrailState.messages.push({seq: ++skyrailSeq, player: name, uuid: String(uuid), body: body})

  if (skyrailState.messages.length > 48) skyrailState.messages.shift()

  skyrailPublish()

  player.sendSystemMessage(Text.of('[Skyrail] Private message delivered to the admin inbox.'))

}



PlayerEvents.chat(event => {

  var message = String(event.getMessage()).trim()

  var prefix = message.match(skyrailMention)

  if (!prefix) return

  try {

    skyrailReceive(event.getEntity(), String(event.getUsername()),

                   message.slice(prefix[0].length).slice(0, 256))

  } catch (_) {

    console.warn('[Skyrail] Could not record a private request.')

    try { event.getEntity().sendSystemMessage(Text.of('[Skyrail] The admin inbox is unavailable.')) } catch (_) {}

  }

  event.cancel()

})



ServerEvents.tick(event => {



  if (++skyrailTicks % 20 !== 0) return



  try {



    if (skyrailTicks % 200 === 0) skyrailPublish()



    var raw = JsonIO.readJson(skyrailOutbox)



    if (raw == null) return



    var request = JSON.parse(JsonIO.toString(raw))



    if (!request || request.session !== skyrailState.session ||



        typeof request.id !== 'string' || !/^[0-9a-f]{32}$/.test(request.id) ||



        (skyrailState.ack && request.id === skyrailState.ack.id) ||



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



    skyrailState.ack = {id: request.id, delivered: delivered, uuid: delivered ? (targetId || null) : null}



    skyrailPublish()



  } catch (_) {



    // A partial file read can be retried on the next tick.



  }



})



