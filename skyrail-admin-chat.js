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

PlayerEvents.chat(event => {
  var message = String(event.message).trim()
  var prefix = message.match(skyrailMention)
  if (!prefix) return
  try {
    var player = String(event.username)
    if (!/^[A-Za-z0-9_]{1,16}$/.test(player)) return
    var uuid = String(event.entity.getUUID())
    try {
      var raw = JsonIO.readJson(skyrailBlocked)
      var blocked = raw == null ? {} : JSON.parse(JsonIO.toString(raw))
      if (blocked[uuid]) return
    } catch (_) {
      event.player.tell('[Skyrail] The admin inbox is unavailable.')
      return
    }
    var now = Date.now()
    if (now - (skyrailLastCall[uuid] || 0) < 3000) return
    skyrailLastCall[uuid] = now
    var body = message.slice(prefix[0].length).slice(0, 256)
    skyrailState.messages.push({seq: ++skyrailSeq, player: player, uuid: uuid, body: body})
    if (skyrailState.messages.length > 48) skyrailState.messages.shift()
    try {
      skyrailPublish()
      event.player.tell('[Skyrail] Private message delivered to the local admin inbox.')
    } catch (_) {
      event.player.tell('[Skyrail] The admin inbox is unavailable.')
    }
  } finally {
    event.cancel()
  }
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
    } else if (request.kind === 'private' &&
               typeof request.player === 'string' && /^[A-Za-z0-9_]{1,16}$/.test(request.player)) {
      var player = players.getPlayerByName(request.player)
      delivered = player != null && String(player.getUUID()) === request.uuid
      if (delivered) player.tell(text)
    } else {
      return
    }
    skyrailState.ack = {id: request.id, delivered: delivered}
    skyrailPublish()
  } catch (_) {
    // A partial file read can be retried on the next tick.
  }
})
