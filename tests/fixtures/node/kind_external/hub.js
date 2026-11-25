function listenDistEvent(queue, eventName) {
  queue.on(eventName, function() {
    var args = Array.prototype.slice.call(arguments);
    args.unshift(eventName);
    queue.emit.apply(queue, args);
  });
}

module.exports = { listenDistEvent };
