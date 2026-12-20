.pragma library

var MAX_RESPONSE = 2 * 1024 * 1024;
var MAX_CHATS = 25;
var MAX_MESSAGES = 60;
var MAX_TEXT = 2000;
var MAX_TITLE = 100;
var TAPBACK_TYPES = ["love", "like", "dislike", "laugh", "emphasize", "question"];
var LEGACY_TAPBACK_LABELS = {
  loved: "love",
  liked: "like",
  disliked: "dislike",
  laughed: "laugh",
  emphasized: "emphasize",
  questioned: "question"
};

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
  if (mime.indexOf("image/") === 0 || /\.(png|jpe?g|webp|gif|heic|heif|bmp)$/.test(name))
    return "image";
  if (mime.indexOf("video/") === 0 || /\.(mp4|mov|m4v|webm|mkv|avi|3gp|ogv)$/.test(name))
    return "video";
  if (mime.indexOf("audio/") === 0 || /\.(m4a|mp3|wav|ogg|opus|flac|aac|caf)$/.test(name))
    return "audio";
  if (
    mime.indexOf("text/") === 0
    || mime === "application/pdf"
    || mime === "application/json"
    || mime === "application/xml"
    || mime === "application/rtf"
    || /\.(md|markdown|txt|pdf|docx?|rtf|csv|tsv|json|ya?ml|toml|xml|html?|log|org|rst|tex|xlsx?|pptx?)$/.test(name)
  )
    return "document";
  return "file";
}

function normalizeReaction(raw) {
  if (typeof raw === "string") {
    var trimmed = raw.trim();
    if (trimmed === "")
      return null;
    var match = /^([A-Za-z]+)(?:\s+(\d+))?$/.exec(trimmed);
    if (!match)
      return null;
    var legacyType = LEGACY_TAPBACK_LABELS[match[1].toLowerCase()] || match[1].toLowerCase();
    if (TAPBACK_TYPES.indexOf(legacyType) < 0)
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
  if (TAPBACK_TYPES.indexOf(rtype) < 0 && !(rtype === "emoji" && emoji !== ""))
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
  if (TAPBACK_TYPES.indexOf(targetType) < 0)
    return Array.isArray(reactions) ? reactions.slice() : [];
  var meName = String(youLabel || "You");
  var list = Array.isArray(reactions) ? reactions : [];
  var next = [];
  var foundTarget = false;

  for (var i = 0; i < list.length; i++) {
    var r = list[i];
    if (!r || !r.type)
      continue;
    var senders = Array.isArray(r.senders) ? r.senders.slice() : [];
    var count = Math.max(1, Number(r.count) || 1);
    var fromMe = r.fromMe === true;

    // Strip any existing "fromMe" contribution before applying the new state
    if (fromMe) {
      count = Math.max(0, count - 1);
      fromMe = false;
      var filtered = [];
      for (var s = 0; s < senders.length; s++) {
        if (senders[s] !== meName && senders[s] !== "You")
          filtered.push(senders[s]);
      }
      senders = filtered;
    }

    if (r.type === targetType && !remove) {
      foundTarget = true;
      count += 1;
      fromMe = true;
      senders.unshift(meName);
    }

    if (count > 0) {
      next.push({
        type: r.type,
        count: count,
        fromMe: fromMe,
        senders: senders.slice(0, 12),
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

  next.sort(function (a, b) {
    var ai = TAPBACK_TYPES.indexOf(a.type);
    var bi = TAPBACK_TYPES.indexOf(b.type);
    if (ai < 0) ai = TAPBACK_TYPES.length;
    if (bi < 0) bi = TAPBACK_TYPES.length;
    if (ai !== bi) return ai - bi;
    return String(a.emoji || "").localeCompare(String(b.emoji || ""));
  });

  return next.slice(0, 8);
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

function applyPendingReactions(messages, pendingReactions, chatGuid, nowMs, youLabel) {
  var base = Array.isArray(messages) ? messages : [];
  var list = Array.isArray(pendingReactions) ? pendingReactions : [];
  if (list.length === 0)
    return { messages: base, pendingReactions: [] };

  var now = Number(nowMs) || Date.now();
  var byGuid = {};
  for (var m = 0; m < base.length; m++) {
    if (base[m] && base[m].guid)
      byGuid[base[m].guid] = base[m];
  }

  var kept = [];
  var activeForGuid = {};
  for (var i = 0; i < list.length; i++) {
    var p = list[i];
    if (!p || !p.messageGuid)
      continue;
    if (p.chatGuid !== chatGuid) {
      kept.push(p);
      continue;
    }
    var target = byGuid[p.messageGuid];
    if (target) {
      var serverMine = userReactionType(target.reactions);
      var desiredMine = p.removed ? "" : p.reaction;
      if (serverMine === desiredMine)
        continue;
    }
    if (p.confirmed && (now - (Number(p.sentAtMs) || 0)) > 20000)
      continue;
    kept.push(p);
    activeForGuid[p.messageGuid] = p;
  }

  var out = [];
  for (var k = 0; k < base.length; k++) {
    var msg = base[k];
    var pend = msg && msg.guid ? activeForGuid[msg.guid] : null;
    if (!pend) {
      out.push(msg);
      continue;
    }
    out.push(Object.assign({}, msg, {
      reactions: applyReactionChange(msg.reactions, pend.reaction, pend.removed === true, youLabel),
      pending: msg.pending === true
    }));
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
  for (var i = 0; i < serverMessages.length; i++) {
    var m = serverMessages[i];
    if (!m)
      continue;
    if (guids.length > 0 && guids.indexOf(m.guid) >= 0)
      return true;
    if (!m.isFromMe)
      continue;
    if (m.dateMs > 0 && m.dateMs < item.sentAtMs - 15000)
      continue;
    var hasText = String(item.text || "") !== "";
    var hasFile = String(item.fileName || "") !== "";
    if (hasText && String(m.text || "").trim() === String(item.text || "").trim())
      return true;
    if (!hasText && hasFile && Array.isArray(m.attachments) && m.attachments.length > 0)
      return true;
  }
  return false;
}

function mergePendingMessages(serverMessages, pendingList, chatGuid, nowMs) {
  var base = Array.isArray(serverMessages) ? serverMessages.slice() : [];
  var keptPending = [];
  var now = Number(nowMs) || Date.now();
  var list = Array.isArray(pendingList) ? pendingList : [];

  for (var i = 0; i < list.length; i++) {
    var item = list[i];
    if (!item)
      continue;
    if (item.chatGuid !== chatGuid) {
      keptPending.push(item);
      continue;
    }
    if (pendingMatchesServer(item, base))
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
    base.push({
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
  return { messages: base, pending: keptPending };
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
    var atts = m && Array.isArray(m.attachments) ? m.attachments : [];
    for (var j = atts.length - 1; j >= 0 && out.length < cap; j--) {
      var a = atts[j];
      if (!a || a.isImage !== true)
        continue;
      var g = String(a.guid || "");
      if (g === "" || seen[g])
        continue;
      if (a.thumbPath || known[g] || failed[g])
        continue;
      seen[g] = true;
      out.push(g);
    }
  }
  return out;
}

function isSafeHttpUrl(url) {
  return /^https?:\/\/[^\s<>"]+$/i.test(String(url || "").trim());
}

function extractLinks(text) {
  var s = String(text || "");
  if (s === "" || s.indexOf("://") < 0)
    return [];
  var re = /https?:\/\/[^\s<>"'`]+/gi;
  var match;
  var seen = {};
  var out = [];
  while ((match = re.exec(s)) !== null && out.length < 5) {
    var raw = match[0];
    // Strip trailing sentence punctuation and unbalanced closing parens
    while (raw.length > 0) {
      if (/[.,!?;:'"]$/.test(raw)) {
        raw = raw.slice(0, -1);
      } else if (raw.endsWith(")") && (raw.split("(").length - 1) < (raw.split(")").length - 1)) {
        raw = raw.slice(0, -1);
      } else {
        break;
      }
    }
    if (!isSafeHttpUrl(raw) || seen[raw])
      continue;
    seen[raw] = true;
    var display = raw.replace(/^https?:\/\/(?:www\.)?/i, "");
    if (display.length > 48)
      display = display.slice(0, 45) + "...";
    out.push({ url: raw, display: display });
  }
  return out;
}

function isSingleLinkMessage(text, links) {
  if (!Array.isArray(links) || links.length !== 1)
    return false;
  return String(text || "").trim() === links[0].url;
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
