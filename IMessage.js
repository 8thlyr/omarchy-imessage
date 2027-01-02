.pragma library

var MAX_RESPONSE = 2 * 1024 * 1024;
var MAX_CHATS = 25;
var MAX_MESSAGES = 60;
var MAX_CACHED_CHATS = 16;
var MAX_CACHED_THUMBS = 240;
var MAX_TEXT = 2000;
var MAX_TITLE = 100;
var TAPBACK_TYPES = ["love", "like", "dislike", "laugh", "emphasize", "question"];
var TAPBACK_RANK = {
  love: 0,
  like: 1,
  dislike: 2,
  laugh: 3,
  emphasize: 4,
  question: 5
};
var LEGACY_TAPBACK_LABELS = {
  loved: "love",
  liked: "like",
  disliked: "dislike",
  laughed: "laugh",
  emphasized: "emphasize",
  questioned: "question"
};

var IMG_EXT_RE = /\.(png|jpe?g|webp|gif|heic|heif|bmp)$/;
var VID_EXT_RE = /\.(mp4|mov|m4v|webm|mkv|avi|3gp|ogv)$/;
var AUD_EXT_RE = /\.(m4a|mp3|wav|ogg|opus|flac|aac|caf)$/;
var DOC_EXT_RE = /\.(md|markdown|txt|pdf|docx?|rtf|csv|tsv|json|ya?ml|toml|xml|html?|log|org|rst|tex|xlsx?|pptx?)$/;
var LEGACY_REACT_RE = /^([A-Za-z]+)(?:\s+(\d+))?$/;
var SAFE_HTTP_URL_RE = /^https?:\/\/[^\s<>"]+$/i;
var URL_SCAN_RE = /https?:\/\/[^\s<>"'`]+/gi;

// --- bounded LRU cache helpers -------------------------------------------

function createLruCache(maxEntries) {
  return {
    maxEntries: Math.max(1, Number(maxEntries) || MAX_CACHED_CHATS),
    order: [],
    entries: {}
  };
}

function cacheGet(cache, key) {
  if (!cache || !cache.entries || !key)
    return undefined;
  var k = String(key);
  if (!Object.prototype.hasOwnProperty.call(cache.entries, k))
    return undefined;
  var order = cache.order;
  if (Array.isArray(order)) {
    var idx = order.indexOf(k);
    if (idx >= 0 && idx !== order.length - 1) {
      order.splice(idx, 1);
      order.push(k);
    }
  }
  return cache.entries[k];
}

function cacheSet(cache, key, value) {
  var target = (cache && cache.entries && Array.isArray(cache.order))
    ? cache
    : createLruCache(MAX_CACHED_CHATS);
  var k = String(key || "");
  if (k === "")
    return target;
  var order = target.order;
  var idx = order.indexOf(k);
  if (idx >= 0)
    order.splice(idx, 1);
  order.push(k);
  target.entries[k] = value;
  var cap = Math.max(1, Number(target.maxEntries) || MAX_CACHED_CHATS);
  while (order.length > cap) {
    var oldest = order.shift();
    if (oldest !== undefined)
      delete target.entries[oldest];
  }
  return target;
}

function cachePutMap(prevMap, prevOrder, updates, maxEntries) {
  var cap = Math.max(1, Number(maxEntries) || MAX_CACHED_THUMBS);
  var curMap = prevMap || {};
  var order = Array.isArray(prevOrder) ? prevOrder.slice() : Object.keys(curMap);
  var changed = false;
  var nextMap = null;
  var keys = updates ? Object.keys(updates) : [];

  for (var i = 0; i < keys.length; i++) {
    var k = keys[i];
    var v = updates[k];
    if (k === "" || v === undefined || v === null || v === "")
      continue;
    if (curMap[k] !== v) {
      if (nextMap === null)
        nextMap = Object.assign({}, curMap);
      nextMap[k] = v;
      changed = true;
    }
    var idx = order.indexOf(k);
    if (idx >= 0)
      order.splice(idx, 1);
    order.push(k);
  }

  if (order.length > cap) {
    if (nextMap === null)
      nextMap = Object.assign({}, curMap);
    while (order.length > cap) {
      var oldest = order.shift();
      if (oldest !== undefined && Object.prototype.hasOwnProperty.call(nextMap, oldest)) {
        delete nextMap[oldest];
        changed = true;
      }
    }
  }

  return {
    map: changed && nextMap !== null ? nextMap : curMap,
    order: order,
    changed: changed
  };
}

// Neutralize HTML/QML rich-text markup before handing dynamic text to
// Omarchy-owned components (tooltips, etc.) whose internal Text format
// defaults to Text.AutoText.
function neutralize(text) {
  var s = String(text === undefined || text === null ? "" : text);
  if (s === "")
    return "";
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\u0000/g, "");
}

function clampString(value, maxLen) {
  var s = String(value === undefined || value === null ? "" : value);
  return s.length > maxLen ? s.slice(0, maxLen) : s;
}

function parseJson(raw) {
  var text = String(raw || "");
  if (text.length > MAX_RESPONSE)
    throw new Error("oversized");
  var trimmed = text.trim();
  if (trimmed === "")
    throw new Error("empty");
  var parsed = JSON.parse(trimmed);
  if (!parsed || typeof parsed !== "object")
    throw new Error("unreadable");
  return parsed;
}

function parseChats(raw) {
  var data = parseJson(raw);
  if (!data.ok) {
    return {
      ok: false,
      error: clampString(data.error || "network", 40),
      detail: clampString(data.detail || "", 200),
      chats: [],
      unreadCount: 0,
      muted: false
    };
  }
  var list = Array.isArray(data.chats) ? data.chats : [];
  var out = [];
  for (var i = 0; i < list.length && out.length < MAX_CHATS; i++) {
    var row = list[i];
    if (!row || typeof row !== "object")
      continue;
    var guid = clampString(row.guid || "", 160);
    if (guid === "")
      continue;
    out.push({
      index: out.length,
      guid: guid,
      title: clampString(row.title || "Unknown", MAX_TITLE),
      subtitle: clampString(row.subtitle || "", 80),
      handle: clampString(row.handle || "", 120),
      isGroup: row.isGroup === true,
      participantCount: Math.max(0, Number(row.participantCount) || 0),
      lastText: clampString(row.lastText || "", 180),
      lastDateMs: Math.max(0, Number(row.lastDateMs) || 0),
      lastFromMe: row.lastFromMe === true,
      unread: row.unread === true
    });
  }
  return {
    ok: true,
    error: "",
    detail: "",
    chats: out,
    unreadCount: Math.max(0, Number(data.unreadCount) || 0),
    muted: data.muted === true
  };
}

function attachmentKind(att) {
  if (!att || typeof att !== "object")
    return "file";
  var k = String(att.kind || "").toLowerCase();
  if (k === "image" || k === "video" || k === "audio" || k === "document" || k === "file")
    return k;
  if (att.isImage === true)
    return "image";
  var mime = String(att.mimeType || "").split(";")[0].trim().toLowerCase();
  var name = String(att.name || "").trim().toLowerCase();
  if (mime.indexOf("image/") === 0 || IMG_EXT_RE.test(name))
    return "image";
  if (mime.indexOf("video/") === 0 || VID_EXT_RE.test(name))
    return "video";
  if (mime.indexOf("audio/") === 0 || AUD_EXT_RE.test(name))
    return "audio";
  if (
    mime.indexOf("text/") === 0
    || mime === "application/pdf"
    || mime === "application/json"
    || mime === "application/xml"
    || mime === "application/rtf"
    || DOC_EXT_RE.test(name)
  )
    return "document";
  return "file";
}

function normalizeReaction(raw) {
  if (typeof raw === "string") {
    var trimmed = raw.trim();
    if (trimmed === "")
      return null;
    var match = LEGACY_REACT_RE.exec(trimmed);
    if (!match)
      return null;
    var legacyType = LEGACY_TAPBACK_LABELS[match[1].toLowerCase()] || match[1].toLowerCase();
    if (TAPBACK_RANK[legacyType] === undefined)
      return null;
    return {
      type: legacyType,
      count: Math.max(1, Math.min(99, Number(match[2]) || 1)),
      fromMe: false,
      senders: [],
      emoji: ""
    };
  }
  if (!raw || typeof raw !== "object")
    return null;
  var rtype = clampString(raw.type || "", 20).toLowerCase();
  var emoji = clampString(raw.emoji || "", 16);
  if (TAPBACK_RANK[rtype] === undefined && !(rtype === "emoji" && emoji !== ""))
    return null;
  var senders = [];
  var rawSenders = Array.isArray(raw.senders) ? raw.senders : [];
  for (var s = 0; s < rawSenders.length && senders.length < 12; s++) {
    var name = clampString(rawSenders[s] || "", 60).trim();
    if (name !== "")
      senders.push(name);
  }
  return {
    type: rtype,
    count: Math.max(1, Math.min(99, Number(raw.count) || Math.max(1, senders.length))),
    fromMe: raw.fromMe === true,
    senders: senders,
    emoji: rtype === "emoji" ? emoji : ""
  };
}

function userReactionType(reactions) {
  var list = Array.isArray(reactions) ? reactions : [];
  for (var i = 0; i < list.length; i++) {
    if (list[i] && list[i].fromMe === true && list[i].type)
      return String(list[i].type);
  }
  return "";
}

function applyReactionChange(reactions, reactionType, remove, youLabel) {
  var targetType = String(reactionType || "").toLowerCase();
  if (TAPBACK_RANK[targetType] === undefined)
    return Array.isArray(reactions) ? reactions.slice() : [];
  var meName = String(youLabel || "You");
  var list = Array.isArray(reactions) ? reactions : [];
  var next = [];
  var foundTarget = false;

  for (var i = 0; i < list.length; i++) {
    var r = list[i];
    if (!r || !r.type)
      continue;
    var fromMe = r.fromMe === true;
    var isTarget = (!remove && r.type === targetType);

    if (!fromMe && !isTarget) {
      next.push(r);
      continue;
    }

    var senders = Array.isArray(r.senders) ? r.senders : [];
    var count = Math.max(1, Number(r.count) || 1);
    var nextSenders;

    // Strip any existing "fromMe" contribution before applying the new state
    if (fromMe) {
      count = Math.max(0, count - 1);
      fromMe = false;
      nextSenders = [];
      for (var s = 0; s < senders.length; s++) {
        if (senders[s] !== meName && senders[s] !== "You")
          nextSenders.push(senders[s]);
      }
    } else {
      nextSenders = senders.slice();
    }

    if (isTarget) {
      foundTarget = true;
      count += 1;
      fromMe = true;
      nextSenders.unshift(meName);
    }

    if (count > 0) {
      next.push({
        type: r.type,
        count: count,
        fromMe: fromMe,
        senders: nextSenders.length > 12 ? nextSenders.slice(0, 12) : nextSenders,
        emoji: r.emoji || ""
      });
    }
  }

  if (!remove && !foundTarget) {
    next.push({
      type: targetType,
      count: 1,
      fromMe: true,
      senders: [meName],
      emoji: ""
    });
  }

  if (next.length > 1) {
    next.sort(function (a, b) {
      var ai = TAPBACK_RANK[a.type];
      var bi = TAPBACK_RANK[b.type];
      if (ai === undefined) ai = TAPBACK_TYPES.length;
      if (bi === undefined) bi = TAPBACK_TYPES.length;
      if (ai !== bi) return ai - bi;
      var ae = String(a.emoji || "");
      var be = String(b.emoji || "");
      return ae < be ? -1 : (ae > be ? 1 : 0);
    });
  }

  return next.length > 8 ? next.slice(0, 8) : next;
}

function normalizeReplyTo(raw) {
  if (!raw || typeof raw !== "object")
    return null;
  var guid = clampString(raw.guid || "", 160).trim();
  if (guid === "")
    return null;
  var senderName = clampString(raw.senderName || "", 80).trim();
  var text = clampString(raw.text || "", 160).trim();
  return {
    guid: guid,
    senderName: senderName || (raw.isFromMe === true ? "You" : "Someone"),
    text: text || "Message",
    isFromMe: raw.isFromMe === true
  };
}

function receiptText(msg, nowMs, locale, readLabel, readAtTemplate, deliveredLabel) {
  if (!msg || msg.isFromMe !== true || msg.pending === true)
    return "";
  var readMs = Math.max(0, Number(msg.dateReadMs) || 0);
  if (readMs > 0) {
    var rel = formatRelativeTime(readMs, nowMs, locale);
    if (rel !== "" && readAtTemplate)
      return String(readAtTemplate).replace("%1", rel);
    return String(readLabel || "Read");
  }
  var deliveredMs = Math.max(0, Number(msg.dateDeliveredMs) || 0);
  if (deliveredMs > 0)
    return String(deliveredLabel || "Delivered");
  return "";
}

function filterChats(chats, query) {
  var list = Array.isArray(chats) ? chats : [];
  var q = String(query || "").trim().toLowerCase();
  if (q === "")
    return list;
  var digits = q.replace(/\D/g, "");
  var out = [];
  for (var i = 0; i < list.length; i++) {
    var c = list[i];
    if (!c || !c.guid)
      continue;
    var title = String(c.title || "").toLowerCase();
    var subtitle = String(c.subtitle || "").toLowerCase();
    var handle = String(c.handle || "").toLowerCase();
    var lastText = String(c.lastText || "").toLowerCase();
    if (
      title.indexOf(q) >= 0
      || subtitle.indexOf(q) >= 0
      || handle.indexOf(q) >= 0
      || lastText.indexOf(q) >= 0
    ) {
      out.push(c);
      continue;
    }
    if (digits.length >= 2) {
      var hayDigits = (handle + " " + subtitle + " " + title).replace(/\D/g, "");
      if (hayDigits.indexOf(digits) >= 0)
        out.push(c);
    }
  }
  return out;
}

// Index of the next unread chat at or after startIndex, wrapping around.
// Returns -1 when no chat in the list is unread.
function nextUnreadIndex(chats, startIndex) {
  var list = Array.isArray(chats) ? chats : [];
  var n = list.length;
  if (n === 0)
    return -1;
  var start = Math.floor(Number(startIndex) || 0);
  if (start < 0 || start >= n)
    start = 0;
  for (var step = 0; step < n; step++) {
    var idx = (start + step) % n;
    var c = list[idx];
    if (c && c.unread === true)
      return idx;
  }
  return -1;
}

function applyPendingReactions(messages, pendingReactions, chatGuid, nowMs, youLabel) {
  var base = Array.isArray(messages) ? messages : [];
  var list = Array.isArray(pendingReactions) ? pendingReactions : [];
  if (list.length === 0)
    return { messages: base, pendingReactions: [] };

  // Partition pending reactions first so empty/other-chat lists avoid scanning N messages.
  var forChat = [];
  var pendingByMsgGuid = {};
  for (var i = 0; i < list.length; i++) {
    var p = list[i];
    if (!p || !p.messageGuid)
      continue;
    if (p.chatGuid === chatGuid) {
      forChat.push(p);
      pendingByMsgGuid[p.messageGuid] = p;
    }
  }
  if (forChat.length === 0)
    return { messages: base, pendingReactions: list };

  var now = Number(nowMs) || Date.now();
  var serverByGuid = {};
  var matchedIdx = [];
  for (var m = 0; m < base.length; m++) {
    var msg = base[m];
    if (msg && msg.guid && pendingByMsgGuid[msg.guid]) {
      serverByGuid[msg.guid] = msg;
      matchedIdx.push(m);
    }
  }

  var kept = [];
  var activeForGuid = {};
  var hasActiveOverlay = false;
  for (var j = 0; j < list.length; j++) {
    var item = list[j];
    if (!item || !item.messageGuid)
      continue;
    if (item.chatGuid !== chatGuid) {
      kept.push(item);
      continue;
    }
    var target = serverByGuid[item.messageGuid];
    if (target) {
      var serverMine = userReactionType(target.reactions);
      var desiredMine = item.removed ? "" : item.reaction;
      if (serverMine === desiredMine)
        continue;
    }
    if (item.confirmed && (now - (Number(item.sentAtMs) || 0)) > 20000)
      continue;
    kept.push(item);
    activeForGuid[item.messageGuid] = item;
    if (target)
      hasActiveOverlay = true;
  }

  if (!hasActiveOverlay)
    return { messages: base, pendingReactions: kept };

  var out = base.slice();
  for (var k = 0; k < matchedIdx.length; k++) {
    var idx = matchedIdx[k];
    var orig = out[idx];
    var pend = activeForGuid[orig.guid];
    if (!pend)
      continue;
    out[idx] = Object.assign({}, orig, {
      reactions: applyReactionChange(orig.reactions, pend.reaction, pend.removed === true, youLabel),
      pending: orig.pending === true
    });
  }
  return { messages: out, pendingReactions: kept };
}

function formatReactionTooltip(reaction, label) {
  var verb = String(label || "");
  if (!reaction || typeof reaction !== "object")
    return verb;
  var senders = Array.isArray(reaction.senders) ? reaction.senders : [];
  if (senders.length === 0)
    return reaction.count > 1 ? (verb + " (" + reaction.count + ")") : verb;
  return verb + ": " + senders.join(", ");
}

function parseMessages(raw) {
  var data = parseJson(raw);
  if (!data.ok) {
    return {
      ok: false,
      error: clampString(data.error || "network", 40),
      detail: clampString(data.detail || "", 200),
      chatGuid: "",
      messages: []
    };
  }
  var list = Array.isArray(data.messages) ? data.messages : [];
  var out = [];
  for (var i = 0; i < list.length && out.length < MAX_MESSAGES; i++) {
    var m = list[i];
    if (!m || typeof m !== "object")
      continue;
    var atts = [];
    var rawAtts = Array.isArray(m.attachments) ? m.attachments : [];
    for (var j = 0; j < rawAtts.length && atts.length < 6; j++) {
      var a = rawAtts[j];
      if (!a || typeof a !== "object")
        continue;
      var aguid = clampString(a.guid || "", 160);
      if (aguid === "")
        continue;
      var akind = attachmentKind(a);
      atts.push({
        guid: aguid,
        name: clampString(a.name || "attachment", 120),
        mimeType: clampString(a.mimeType || "", 80),
        totalBytes: Math.max(0, Number(a.totalBytes) || 0),
        isImage: a.isImage === true || akind === "image",
        kind: akind,
        thumbPath: clampString(a.thumbPath || "", 400)
      });
    }
    var reacts = [];
    var rawReacts = Array.isArray(m.reactions) ? m.reactions : [];
    for (var r = 0; r < rawReacts.length && reacts.length < 8; r++) {
      var normReact = normalizeReaction(rawReacts[r]);
      if (normReact)
        reacts.push(normReact);
    }

    out.push({
      guid: clampString(m.guid || ("m-" + i), 160),
      text: clampString(m.text || "", MAX_TEXT),
      isFromMe: m.isFromMe === true,
      dateMs: Math.max(0, Number(m.dateMs) || 0),
      dateDeliveredMs: Math.max(0, Number(m.dateDeliveredMs) || 0),
      dateReadMs: Math.max(0, Number(m.dateReadMs) || 0),
      senderName: clampString(m.senderName || "", 80),
      attachments: atts,
      reactions: reacts,
      replyTo: normalizeReplyTo(m.replyTo)
    });
  }
  return {
    ok: true,
    error: "",
    detail: "",
    chatGuid: clampString(data.chatGuid || "", 160),
    messages: out
  };
}

function initials(title, isGroup) {
  if (isGroup)
    return "";
  var s = String(title || "").trim();
  if (s === "")
    return "?";
  var words = s.replace(/[^A-Za-z0-9 ]+/g, " ").trim().split(/\s+/);
  if (words.length >= 2 && /[A-Za-z]/.test(words[0]) && /[A-Za-z]/.test(words[1]))
    return (words[0].charAt(0) + words[1].charAt(0)).toUpperCase();
  if (words.length >= 1 && /[A-Za-z]/.test(words[0]))
    return words[0].slice(0, 2).toUpperCase();
  var digits = s.replace(/\D/g, "");
  if (digits.length >= 2)
    return digits.slice(-2);
  return s.slice(0, 2).toUpperCase();
}

function formatBytes(bytes) {
  var n = Math.max(0, Number(bytes) || 0);
  if (n < 1024)
    return n + " B";
  if (n < 1024 * 1024)
    return (n / 1024).toFixed(1) + " KB";
  return (n / (1024 * 1024)).toFixed(1) + " MB";
}

function formatRelativeTime(tsMs, nowMs, locale) {
  var t = Number(tsMs) || 0;
  if (t <= 0)
    return "";
  var d = new Date(t);
  var now = new Date(nowMs || Date.now());
  var sameDay = d.getFullYear() === now.getFullYear()
    && d.getMonth() === now.getMonth()
    && d.getDate() === now.getDate();
  if (sameDay)
    return locale ? d.toLocaleTimeString(locale, "h:mm AP") : d.toTimeString().slice(0, 5);
  var diffDays = Math.floor((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
    - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / 86400000);
  if (diffDays === 1)
    return "Yesterday";
  if (diffDays > 1 && diffDays < 7)
    return locale ? d.toLocaleDateString(locale, "ddd") : ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()];
  return locale ? d.toLocaleDateString(locale, "MMM d") : (d.getMonth() + 1) + "/" + d.getDate();
}

function formatBubbleTime(tsMs, locale) {
  var t = Number(tsMs) || 0;
  if (t <= 0)
    return "";
  var d = new Date(t);
  return locale ? d.toLocaleTimeString(locale, "h:mm AP") : d.toTimeString().slice(0, 5);
}

function formatTimestampHeader(tsMs, nowMs, locale) {
  var t = Number(tsMs) || 0;
  if (t <= 0)
    return "";
  var rel = formatRelativeTime(t, nowMs, locale);
  var bt = formatBubbleTime(t, locale);
  if (rel !== "" && bt !== "" && rel !== bt)
    return rel + " · " + bt;
  return rel || bt;
}

function chatsEqual(a, b) {
  if (a === b)
    return true;
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length)
    return false;
  for (var i = 0; i < a.length; i++) {
    var x = a[i];
    var y = b[i];
    if (x === y)
      continue;
    if (!x || !y)
      return false;
    if (
      x.guid !== y.guid
      || x.title !== y.title
      || x.subtitle !== y.subtitle
      || x.handle !== y.handle
      || x.isGroup !== y.isGroup
      || x.participantCount !== y.participantCount
      || x.lastText !== y.lastText
      || x.lastDateMs !== y.lastDateMs
      || x.lastFromMe !== y.lastFromMe
      || x.unread !== y.unread
    )
      return false;
  }
  return true;
}

function reactionsEqual(a, b) {
  var al = Array.isArray(a) ? a.length : 0;
  var bl = Array.isArray(b) ? b.length : 0;
  if (al !== bl)
    return false;
  for (var i = 0; i < al; i++) {
    var x = a[i];
    var y = b[i];
    if (x === y)
      continue;
    if (!x || !y)
      return false;
    if (x.type !== y.type || x.count !== y.count || x.fromMe !== y.fromMe || x.emoji !== y.emoji)
      return false;
    var xs = Array.isArray(x.senders) ? x.senders : [];
    var ys = Array.isArray(y.senders) ? y.senders : [];
    if (xs.length !== ys.length)
      return false;
    for (var s = 0; s < xs.length; s++) {
      if (xs[s] !== ys[s])
        return false;
    }
  }
  return true;
}

function attachmentsEqual(a, b) {
  var al = Array.isArray(a) ? a.length : 0;
  var bl = Array.isArray(b) ? b.length : 0;
  if (al !== bl)
    return false;
  for (var i = 0; i < al; i++) {
    var x = a[i];
    var y = b[i];
    if (x === y)
      continue;
    if (!x || !y)
      return false;
    if (
      x.guid !== y.guid
      || x.name !== y.name
      || x.mimeType !== y.mimeType
      || x.totalBytes !== y.totalBytes
      || x.isImage !== y.isImage
      || x.kind !== y.kind
      || x.thumbPath !== y.thumbPath
    )
      return false;
  }
  return true;
}

function messagesEqual(a, b) {
  if (a === b)
    return true;
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length)
    return false;
  for (var i = 0; i < a.length; i++) {
    var x = a[i];
    var y = b[i];
    if (x === y)
      continue;
    if (!x || !y)
      return false;
    if (
      x.guid !== y.guid
      || x.text !== y.text
      || x.isFromMe !== y.isFromMe
      || x.dateMs !== y.dateMs
      || x.dateDeliveredMs !== y.dateDeliveredMs
      || x.dateReadMs !== y.dateReadMs
      || x.senderName !== y.senderName
      || (x.pending === true) !== (y.pending === true)
    )
      return false;
    var xr = x.replyTo;
    var yr = y.replyTo;
    if (Boolean(xr) !== Boolean(yr))
      return false;
    if (xr && yr && (xr.guid !== yr.guid || xr.senderName !== yr.senderName || xr.text !== yr.text || xr.isFromMe !== yr.isFromMe))
      return false;
    if (!attachmentsEqual(x.attachments, y.attachments))
      return false;
    if (!reactionsEqual(x.reactions, y.reactions))
      return false;
  }
  return true;
}

function showTimeBreak(prevMs, currMs) {
  if (!prevMs)
    return true;
  return Math.abs(currMs - prevMs) > 20 * 60 * 1000;
}

function fileUrl(localPath) {
  var p = String(localPath || "");
  if (p === "")
    return "";
  if (p.indexOf("file://") === 0)
    return p;
  return "file://" + encodeURI(p).replace(/#/g, "%23").replace(/\?/g, "%3F");
}

function pendingMatchesServer(item, serverMessages) {
  var guids = Array.isArray(item.serverGuids) ? item.serverGuids : [];
  var itemText = String(item.text || "").trim();
  var hasText = String(item.text || "") !== "";
  var hasFile = String(item.fileName || "") !== "";
  var minDate = item.sentAtMs - 15000;
  for (var i = 0; i < serverMessages.length; i++) {
    var m = serverMessages[i];
    if (!m)
      continue;
    if (guids.length > 0 && guids.indexOf(m.guid) >= 0)
      return true;
    if (!m.isFromMe)
      continue;
    if (m.dateMs > 0 && m.dateMs < minDate)
      continue;
    if (hasText && String(m.text || "").trim() === itemText)
      return true;
    if (!hasText && hasFile && Array.isArray(m.attachments) && m.attachments.length > 0)
      return true;
  }
  return false;
}

function mergePendingMessages(serverMessages, pendingList, chatGuid, nowMs) {
  var src = Array.isArray(serverMessages) ? serverMessages : [];
  var list = Array.isArray(pendingList) ? pendingList : [];
  if (list.length === 0)
    return { messages: src, pending: [] };

  // Fast path: if no pending message belongs to this chat, avoid copying/scanning src.
  var minSentAt = Infinity;
  var hasForChat = false;
  for (var c = 0; c < list.length; c++) {
    var cand = list[c];
    if (cand && cand.chatGuid === chatGuid) {
      hasForChat = true;
      var sat = Number(cand.sentAtMs) || 0;
      if (sat < minSentAt)
        minSentAt = sat;
    }
  }
  if (!hasForChat)
    return { messages: src, pending: list };

  // Single O(N) pass over serverMessages to build O(1) guid lookup + recent outgoing slice.
  var serverGuidSet = {};
  var recentMe = [];
  var cutoffMs = minSentAt - 15000;
  for (var s = 0; s < src.length; s++) {
    var sm = src[s];
    if (!sm)
      continue;
    if (sm.guid)
      serverGuidSet[sm.guid] = true;
    if (sm.isFromMe && (sm.dateMs === 0 || sm.dateMs >= cutoffMs)) {
      recentMe.push({
        dateMs: sm.dateMs,
        trimmedText: String(sm.text || "").trim(),
        hasAtts: Array.isArray(sm.attachments) && sm.attachments.length > 0
      });
    }
  }

  var keptPending = [];
  var appended = null;
  var now = Number(nowMs) || Date.now();

  for (var i = 0; i < list.length; i++) {
    var item = list[i];
    if (!item)
      continue;
    if (item.chatGuid !== chatGuid) {
      keptPending.push(item);
      continue;
    }

    var matched = false;
    var guids = Array.isArray(item.serverGuids) ? item.serverGuids : [];
    for (var g = 0; g < guids.length; g++) {
      if (serverGuidSet[guids[g]]) {
        matched = true;
        break;
      }
    }
    if (!matched && recentMe.length > 0) {
      var rawText = String(item.text || "");
      var hasText = rawText !== "";
      var trimmedItemText = hasText ? rawText.trim() : "";
      var hasFile = String(item.fileName || "") !== "";
      var itemCutoff = item.sentAtMs - 15000;
      for (var r = 0; r < recentMe.length; r++) {
        var rm = recentMe[r];
        if (rm.dateMs > 0 && rm.dateMs < itemCutoff)
          continue;
        if (hasText && rm.trimmedText === trimmedItemText) {
          matched = true;
          break;
        }
        if (!hasText && hasFile && rm.hasAtts) {
          matched = true;
          break;
        }
      }
    }

    if (matched)
      continue;
    if (item.confirmed && (now - item.sentAtMs) > 30000)
      continue;

    keptPending.push(item);
    var atts = [];
    if (item.fileName) {
      var pendingKind = item.fileKind || attachmentKind({
        name: item.fileName,
        mimeType: item.fileMime || "",
        isImage: item.isImage === true
      });
      atts.push({
        guid: item.localId + "-att",
        name: item.fileName,
        mimeType: String(item.fileMime || ""),
        totalBytes: item.fileSize || 0,
        isImage: item.isImage === true || pendingKind === "image",
        kind: pendingKind,
        thumbPath: (item.isImage === true || pendingKind === "image") ? String(item.filePath || "") : ""
      });
    }
    if (appended === null)
      appended = src.slice();
    appended.push({
      guid: item.localId,
      text: String(item.text || ""),
      isFromMe: true,
      dateMs: item.dateMs || item.sentAtMs,
      dateDeliveredMs: 0,
      dateReadMs: 0,
      senderName: "",
      attachments: atts,
      reactions: [],
      replyTo: normalizeReplyTo(item.replyTo),
      pending: !item.confirmed
    });
  }
  return { messages: appended !== null ? appended : src, pending: keptPending };
}

function collectMissingThumbGuids(messages, thumbPaths, thumbFailed, maxCount) {
  var list = Array.isArray(messages) ? messages : [];
  var known = thumbPaths || {};
  var failed = thumbFailed || {};
  var cap = Math.max(1, Number(maxCount) || 24);
  var seen = {};
  var out = [];
  // Newest messages first so images currently visible at the bottom load first.
  for (var i = list.length - 1; i >= 0 && out.length < cap; i--) {
    var m = list[i];
    var atts = m ? m.attachments : null;
    if (!atts || atts.length === 0)
      continue;
    for (var j = atts.length - 1; j >= 0 && out.length < cap; j--) {
      var a = atts[j];
      if (!a || a.isImage !== true || a.thumbPath)
        continue;
      var g = a.guid;
      if (!g || seen[g] || known[g] || failed[g])
        continue;
      var gs = String(g);
      if (gs === "")
        continue;
      seen[gs] = true;
      out.push(gs);
    }
  }
  return out;
}

function isSafeHttpUrl(url) {
  return SAFE_HTTP_URL_RE.test(String(url || "").trim());
}

function extractLinks(text) {
  var s = String(text || "");
  if (s.length < 10 || s.indexOf("://") < 0)
    return [];
  URL_SCAN_RE.lastIndex = 0;
  var match;
  var seen = null;
  var out = [];
  while ((match = URL_SCAN_RE.exec(s)) !== null && out.length < 5) {
    var raw = match[0];
    var end = raw.length;
    var openParens = -1;
    var closeParens = 0;
    // Strip trailing sentence punctuation and unbalanced closing parens in O(L)
    while (end > 0) {
      var ch = raw.charCodeAt(end - 1);
      // . , ! ? ; : ' "
      if (ch === 46 || ch === 44 || ch === 33 || ch === 63 || ch === 59 || ch === 58 || ch === 39 || ch === 34) {
        end--;
      } else if (ch === 41) { // ')'
        if (openParens < 0) {
          openParens = 0;
          closeParens = 0;
          for (var k = 0; k < end; k++) {
            var c = raw.charCodeAt(k);
            if (c === 40) openParens++;
            else if (c === 41) closeParens++;
          }
        }
        if (openParens < closeParens) {
          closeParens--;
          end--;
        } else {
          break;
        }
      } else {
        break;
      }
    }
    if (end !== raw.length)
      raw = raw.slice(0, end);
    // URL_SCAN_RE already matched ^https?://[^\s<>"'`]+$; verify non-empty host/path
    var c4 = raw.charCodeAt(4);
    var schemeLen = (c4 === 115 || c4 === 83) ? 8 : 7; // "https://" vs "http://"
    if (raw.length <= schemeLen)
      continue;
    if (out.length === 1) {
      if (out[0].url === raw)
        continue;
    } else if (out.length > 1) {
      if (seen === null) {
        seen = {};
        for (var u = 0; u < out.length; u++)
          seen[out[u].url] = true;
      }
      if (seen[raw])
        continue;
      seen[raw] = true;
    }
    var dispStart = schemeLen;
    if (
      raw.length >= dispStart + 4
      && (raw.charCodeAt(dispStart) === 119 || raw.charCodeAt(dispStart) === 87)
      && (raw.charCodeAt(dispStart + 1) === 119 || raw.charCodeAt(dispStart + 1) === 87)
      && (raw.charCodeAt(dispStart + 2) === 119 || raw.charCodeAt(dispStart + 2) === 87)
      && raw.charCodeAt(dispStart + 3) === 46
    ) {
      dispStart += 4;
    }
    var display = raw.length - dispStart > 48
      ? raw.slice(dispStart, dispStart + 45) + "..."
      : raw.slice(dispStart);
    out.push({ url: raw, display: display });
  }
  return out;
}

function isSingleLinkMessage(text, links) {
  if (!Array.isArray(links) || links.length !== 1)
    return false;
  return String(text || "").trim() === links[0].url;
}

// --- 2FA / OTP verification code extraction ------------------------------

var WEB_OTP_RE = /(?:^|\n)@[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\s+#([0-9]{4,8}|[0-9]{3}[-\s][0-9]{3})(?![0-9])/i;
var GOOGLE_OTP_RE = /(?:^|[^A-Za-z0-9])G-([0-9]{6})(?![0-9])/;
var STRIP_URL_RE = /https?:\/\/\S+/gi;
var STRIP_EMAIL_RE = /\b[^\s@]+@[^\s@]+\.[^\s@]+\b/g;
var STRIP_PHONE_RE = /(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b/g;
var STRIP_CURRENCY_RE = /[$€£¥]\s?\d[\d,]*(?:\.\d+)?/g;
var STRIP_DATE_RE = /\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}\/\d{1,2}\/\d{2,4})\b/g;
var NON_OTP_CODE_PREFIX_RE = /\b(?:promo|coupon|discount|referral|zip|postal|area|country|dress|source|error|status|gift|voucher)\s+code\b/gi;
var OTP_KEYWORD_RE = /\b(?:verification|verify|verifying|one[- ]time|otp|2fa|mfa|passcode|pass\s*code|security\s+code|login\s+code|sign[- ]?in\s+code|auth(?:entication|orization)?\s+code|confirmation\s+code|access\s+code|validation\s+code|reset\s+code|recovery\s+code|account\s+code|pin|code)\b/i;
var OTP_AFTER_KW_RE = /\b(?:verification|verify|verifying|one[- ]time|otp|2fa|mfa|passcode|pass\s*code|security\s+code|login\s+code|sign[- ]?in\s+code|auth(?:entication|orization)?\s+code|confirmation\s+code|access\s+code|validation\s+code|reset\s+code|recovery\s+code|account\s+code|pin|code)\b[^.!?\n]{0,40}?(?:^|[^\d])(\d{4,8}|\d{3}[-\s]\d{3}|\d{4}[-\s]\d{4})(?![\d])/i;
var OTP_BEFORE_KW_RE = /(?:^|[^\d])(\d{4,8}|\d{3}[-\s]\d{3})(?!\d)[^.!?\n]{0,36}?\b(?:is\s+(?:your|the)\b[^.!?\n]{0,28}?\b(?:code|otp|passcode|pin|verification|2fa|one[- ]time)|to\s+(?:verify|confirm|sign\s*in|log\s*in|authenticate))\b/i;
var OTP_ALNUM_RE = /\b(?:verification|security|login|sign[- ]?in|confirmation|one[- ]time|2fa|auth(?:entication)?)\s+(?:code|otp|passcode)\s*(?:is\b|:)\s*([A-Z0-9]{6,8})\b|\b(?:otp|passcode|2fa\s+code)\s*(?:is\b|:)\s*([A-Z0-9]{6,8})\b/i;
var OTP_BARE_RE = /^(\d{5,8}|\d{3}-\d{3})\.?$/;
var OTP_UNIT_FOLLOW_RE = /^\s*(?:min(?:s|utes?)?|sec(?:s|onds?)?|hr|hrs|hours?|days?|%|am|pm)\b/i;
var OTP_TOKEN_SCAN_RE = /(?:^|[^\d])(\d{4,8}|\d{3}-\d{3})(?!\d)/g;

function normalizeAuthCode(raw) {
  var code = String(raw || "").replace(/[-\s]/g, "").trim();
  if (code.length < 4 || code.length > 8)
    return "";
  if (!/^[A-Za-z0-9]+$/.test(code) || !/\d/.test(code))
    return "";
  return code;
}

function isLikelyYear(code) {
  if (!/^\d{4}$/.test(code))
    return false;
  var n = Number(code);
  return n >= 1900 && n <= 2099;
}

function extractAuthCode(text) {
  var s = String(text || "");
  if (s.length < 4 || s.length > MAX_TEXT || !/\d/.test(s))
    return "";

  var trimmed = s.trim();
  var webMatch = WEB_OTP_RE.exec(s);
  if (webMatch)
    return normalizeAuthCode(webMatch[1]);

  var googleMatch = GOOGLE_OTP_RE.exec(s);
  if (googleMatch)
    return normalizeAuthCode(googleMatch[1]);

  var bareMatch = OTP_BARE_RE.exec(trimmed);
  if (bareMatch)
    return normalizeAuthCode(bareMatch[1]);

  var cleaned = s
    .replace(STRIP_URL_RE, " ")
    .replace(STRIP_EMAIL_RE, " ")
    .replace(STRIP_PHONE_RE, " ")
    .replace(STRIP_CURRENCY_RE, " ")
    .replace(STRIP_DATE_RE, " ")
    .replace(NON_OTP_CODE_PREFIX_RE, " ");

  if (!OTP_KEYWORD_RE.test(cleaned))
    return "";

  var afterMatch = OTP_AFTER_KW_RE.exec(cleaned);
  if (afterMatch) {
    var tail = cleaned.slice(afterMatch.index + afterMatch[0].length);
    if (!OTP_UNIT_FOLLOW_RE.test(tail)) {
      var c1 = normalizeAuthCode(afterMatch[1]);
      if (c1 !== "")
        return c1;
    }
  }

  var beforeMatch = OTP_BEFORE_KW_RE.exec(cleaned);
  if (beforeMatch) {
    var c2 = normalizeAuthCode(beforeMatch[1]);
    if (c2 !== "")
      return c2;
  }

  var alnumMatch = OTP_ALNUM_RE.exec(cleaned);
  if (alnumMatch) {
    var tok = String(alnumMatch[1] || alnumMatch[2] || "");
    if (/[A-Z]/.test(tok) && /\d/.test(tok) && tok === tok.toUpperCase())
      return normalizeAuthCode(tok);
  }

  if (cleaned.length <= 280) {
    OTP_TOKEN_SCAN_RE.lastIndex = 0;
    var candidates = [];
    var m;
    while ((m = OTP_TOKEN_SCAN_RE.exec(cleaned)) !== null && candidates.length < 6) {
      var afterTok = cleaned.slice(m.index + m[0].length);
      if (OTP_UNIT_FOLLOW_RE.test(afterTok))
        continue;
      var cand = normalizeAuthCode(m[1]);
      if (cand !== "" && !isLikelyYear(cand))
        candidates.push(cand);
    }
    for (var i = 0; i < candidates.length; i++) {
      if (candidates[i].length === 6)
        return candidates[i];
    }
    if (candidates.length > 0)
      return candidates[0];
  }

  return "";
}

function findLatestAuthCode(chats, nowMs, maxAgeMs) {
  if (!Array.isArray(chats) || chats.length === 0)
    return null;
  var now = Number(nowMs) || Date.now();
  var limit = maxAgeMs === undefined ? (15 * 60 * 1000) : Number(maxAgeMs);
  var best = null;
  for (var i = 0; i < chats.length; i++) {
    var c = chats[i];
    if (!c || c.lastFromMe)
      continue;
    var dateMs = Number(c.lastDateMs) || 0;
    if (limit > 0 && dateMs > 0 && (now - dateMs) > limit)
      continue;
    var code = extractAuthCode(c.lastText);
    if (code === "")
      continue;
    if (!best || dateMs > best.dateMs) {
      best = {
        code: code,
        chatGuid: String(c.guid || ""),
        title: String(c.title || ""),
        dateMs: dateMs
      };
    }
  }
  return best;
}

function findLatestThreadAuthCode(messages) {
  if (!Array.isArray(messages) || messages.length === 0)
    return null;
  for (var i = messages.length - 1; i >= 0; i--) {
    var msg = messages[i];
    if (!msg || msg.isFromMe)
      continue;
    var code = extractAuthCode(msg.text);
    if (code !== "") {
      return {
        code: code,
        messageGuid: String(msg.guid || ""),
        dateMs: Number(msg.dateMs) || 0
      };
    }
  }
  return null;
}

function parseContacts(raw) {
  var data = parseJson(raw);
  if (!data.ok || !Array.isArray(data.contacts))
    return [];
  var out = [];
  for (var i = 0; i < data.contacts.length && out.length < 200; i++) {
    var c = data.contacts[i];
    if (!c || typeof c !== "object")
      continue;
    var handle = clampString(c.handle || "", 120);
    if (handle === "")
      continue;
    out.push({
      handle: handle,
      name: clampString(c.name || handle, 80),
      displayHandle: clampString(c.displayHandle || handle, 80)
    });
  }
  return out;
}

function filterSuggestions(query, chats, contacts, maxCount) {
  var q = String(query || "").trim().toLowerCase();
  if (q === "")
    return [];
  // Match against the last comma-separated token being typed
  var parts = q.split(/[,;]/);
  var token = parts[parts.length - 1].trim();
  if (token === "")
    return [];
  var digits = token.replace(/\D/g, "");
  var cap = Math.max(1, Number(maxCount) || 5);
  var out = [];
  var seen = {};

  function matches(label, handle) {
    var l = String(label || "").toLowerCase();
    var h = String(handle || "").toLowerCase();
    if (l.indexOf(token) >= 0 || h.indexOf(token) >= 0)
      return true;
    if (digits.length >= 2 && h.replace(/\D/g, "").indexOf(digits) >= 0)
      return true;
    return false;
  }

  var chatList = Array.isArray(chats) ? chats : [];
  for (var i = 0; i < chatList.length && out.length < cap; i++) {
    var ch = chatList[i];
    if (!ch || !ch.guid)
      continue;
    var key = ch.handle || ch.guid;
    if (seen[key])
      continue;
    if (matches(ch.title, ch.handle || ch.subtitle)) {
      seen[key] = true;
      out.push({
        kind: "chat",
        title: ch.title,
        subtitle: ch.subtitle || ch.handle || "",
        handle: ch.handle || "",
        chat: ch
      });
    }
  }

  var contactList = Array.isArray(contacts) ? contacts : [];
  for (var j = 0; j < contactList.length && out.length < cap; j++) {
    var co = contactList[j];
    if (!co || !co.handle || seen[co.handle])
      continue;
    if (matches(co.name, co.handle)) {
      seen[co.handle] = true;
      out.push({
        kind: "contact",
        title: co.name,
        subtitle: co.displayHandle || co.handle,
        handle: co.handle,
        chat: null
      });
    }
  }
  return out;
}
