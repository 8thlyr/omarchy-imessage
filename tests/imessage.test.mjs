import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const repoRoot = path.resolve(import.meta.dirname, "..");

function loadIMessageJs() {
  const src = fs.readFileSync(path.join(repoRoot, "IMessage.js"), "utf8")
    .replace(/^\.pragma\s+library\s*\n/, "");
  const sandbox = { Date, Math, Number, String, Array, Object, Error, JSON, encodeURI };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  return sandbox;
}

const M = loadIMessageJs();

test("neutralize escapes markup-shaped input and strips NUL", () => {
  const hostile = '<img src="https://example.invalid/tracker"> & <b>hi</b>\u0000';
  const safe = M.neutralize(hostile);
  assert.equal(safe, "&lt;img src=\"https://example.invalid/tracker\"&gt; &amp; &lt;b&gt;hi&lt;/b&gt;");
  assert.equal(M.neutralize(null), "");
  assert.equal(M.neutralize(undefined), "");
});

test("parseChats bounds list, clamps fields, and rejects oversized responses", () => {
  const big = "x".repeat(M.MAX_RESPONSE + 10);
  assert.throws(() => M.parseChats(big), /oversized/);

  const raw = JSON.stringify({
    ok: true,
    unreadCount: 2,
    chats: [
      {
        guid: "iMessage;-;+16305550142",
        title: "A".repeat(200),
        subtitle: "(630) 555-0142",
        handle: "+16305550142",
        isGroup: false,
        participantCount: 1,
        lastText: "hello",
        lastDateMs: 1797300000000,
        lastFromMe: false,
        unread: true
      }
    ]
  });
  const parsed = M.parseChats(raw);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.unreadCount, 2);
  assert.equal(parsed.chats.length, 1);
  assert.equal(parsed.chats[0].title.length, M.MAX_TITLE);
  assert.equal(parsed.chats[0].unread, true);
});

test("parseMessages keeps attachments and reactions bounded", () => {
  const raw = JSON.stringify({
    ok: true,
    chatGuid: "iMessage;-;+16305550142",
    messages: [
      {
        guid: "m1",
        text: "Check this out",
        isFromMe: true,
        dateMs: 1797300000000,
        senderName: "",
        attachments: [
          { guid: "a1", name: "pic.png", mimeType: "image/png", totalBytes: 1024, isImage: true, kind: "image", thumbPath: "/tmp/t.png" },
          { guid: "a2", name: "clip.mp4", mimeType: "video/mp4", totalBytes: 11065177, isImage: false, thumbPath: "" },
          { guid: "a3", name: "notes.md", mimeType: "text/markdown", totalBytes: 2048, isImage: false, thumbPath: "" }
        ],
        reactions: [
          { type: "love", count: 1, fromMe: true, senders: ["You"] },
          "Laughed 2"
        ]
      }
    ]
  });
  const parsed = M.parseMessages(raw);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.messages.length, 1);
  assert.equal(parsed.messages[0].attachments.length, 3);
  assert.equal(parsed.messages[0].attachments[0].kind, "image");
  assert.equal(parsed.messages[0].attachments[1].kind, "video");
  assert.equal(parsed.messages[0].attachments[2].kind, "document");
  assert.equal(parsed.messages[0].reactions.length, 2);
  assert.deepEqual(
    { ...parsed.messages[0].reactions[0], senders: Array.from(parsed.messages[0].reactions[0].senders) },
    { type: "love", count: 1, fromMe: true, senders: ["You"], emoji: "" }
  );
  assert.equal(parsed.messages[0].reactions[1].type, "laugh");
  assert.equal(parsed.messages[0].reactions[1].count, 2);
});

test("applyReactionChange and applyPendingReactions toggle, switch, and reconcile Tapbacks", () => {
  const base = [{ type: "like", count: 1, fromMe: false, senders: ["Noah"], emoji: "" }];

  // Add own like onto existing like from Noah -> count 2, You first
  const added = Array.from(M.applyReactionChange(base, "like", false, "You"));
  assert.equal(added.length, 1);
  assert.equal(added[0].type, "like");
  assert.equal(added[0].count, 2);
  assert.equal(added[0].fromMe, true);
  assert.deepEqual(Array.from(added[0].senders), ["You", "Noah"]);

  // Switch own reaction from like to love -> Noah's like remains, You moved to love
  const switched = Array.from(M.applyReactionChange(added, "love", false, "You"));
  assert.equal(switched.length, 2);
  assert.equal(switched[0].type, "love");
  assert.equal(switched[0].fromMe, true);
  assert.equal(switched[1].type, "like");
  assert.equal(switched[1].count, 1);
  assert.equal(switched[1].fromMe, false);
  assert.deepEqual(Array.from(switched[1].senders), ["Noah"]);

  // Remove own love -> only Noah's like remains
  const removed = Array.from(M.applyReactionChange(switched, "love", true, "You"));
  assert.equal(removed.length, 1);
  assert.equal(removed[0].type, "like");
  assert.equal(removed[0].fromMe, false);

  // Optimistic pending reaction reconciles cleanly once server reflects it
  const now = 1797300020000;
  const serverBefore = [{
    guid: "m1",
    text: "Hi",
    isFromMe: true,
    dateMs: now,
    dateDeliveredMs: now + 100,
    dateReadMs: now + 200,
    senderName: "",
    attachments: [],
    reactions: base,
    replyTo: { guid: "m0", senderName: "Noah", text: "Earlier msg", isFromMe: false }
  }];
  const pending = [{ localId: "r1", chatGuid: "c1", messageGuid: "m1", reaction: "like", removed: false, sentAtMs: now, confirmed: true }];
  const overlay = M.applyPendingReactions(serverBefore, pending, "c1", now + 500, "You");
  assert.equal(overlay.messages[0].reactions[0].count, 2);
  assert.equal(overlay.messages[0].reactions[0].fromMe, true);
  assert.equal(overlay.messages[0].replyTo.guid, "m0");
  assert.equal(overlay.messages[0].dateDeliveredMs, now + 100);
  assert.equal(overlay.messages[0].dateReadMs, now + 200);
  assert.equal(overlay.pendingReactions.length, 1);

  const serverAfter = [{ guid: "m1", text: "Hi", isFromMe: false, dateMs: now, senderName: "Noah", attachments: [], reactions: added }];
  const reconciled = M.applyPendingReactions(serverAfter, pending, "c1", now + 1000, "You");
  assert.equal(reconciled.pendingReactions.length, 0);

  assert.equal(M.formatReactionTooltip(added[0], "Liked"), "Liked: You, Noah");
});

test("attachmentKind classifies images, videos, audio, documents, and generic files", () => {
  assert.equal(M.attachmentKind({ name: "demo.mp4", mimeType: "video/mp4" }), "video");
  assert.equal(M.attachmentKind({ name: "clip.MOV", mimeType: "" }), "video");
  assert.equal(M.attachmentKind({ name: "README.md", mimeType: "text/markdown" }), "document");
  assert.equal(M.attachmentKind({ name: "spec.pdf", mimeType: "" }), "document");
  assert.equal(M.attachmentKind({ name: "memo.m4a", mimeType: "audio/mp4" }), "audio");
  assert.equal(M.attachmentKind({ name: "archive.bin", mimeType: "application/octet-stream" }), "file");
});

test("initials, formatBytes, and fileUrl handle edge cases", () => {
  assert.equal(M.initials("Jane Doe", false), "JD");
  assert.equal(M.initials("(630) 555-0142", false), "42");
  assert.equal(M.initials("locks", true), "");
  assert.equal(M.formatBytes(512), "512 B");
  assert.equal(M.formatBytes(2048), "2.0 KB");
  assert.equal(M.formatBytes(2 * 1024 * 1024), "2.0 MB");
  assert.equal(M.fileUrl("/tmp/a b#1.png"), "file:///tmp/a%20b%231.png");
});

test("mergePendingMessages shows optimistic sends immediately and deduplicates once server catches up", () => {
  const now = 1797300010000;
  const pending = [{
    localId: "pending-1",
    chatGuid: "iMessage;+;chat999",
    text: "Heading over now",
    filePath: "",
    fileName: "",
    fileSize: 0,
    isImage: false,
    sentAtMs: now - 1000,
    dateMs: now - 1000,
    confirmed: false,
    serverGuids: []
  }];

  // Before BlueBubbles chat.db indexes the group send: optimistic bubble stays visible
  const before = M.mergePendingMessages([], pending, "iMessage;+;chat999", now);
  assert.equal(before.messages.length, 1);
  assert.equal(before.messages[0].text, "Heading over now");
  assert.equal(before.messages[0].pending, true);
  assert.equal(before.pending.length, 1);

  // Confirmed with server guid, still lagging in chat.db: stays visible without "pending" dim
  pending[0].confirmed = true;
  pending[0].serverGuids = ["real-guid-1"];
  const confirmed = M.mergePendingMessages([], pending, "iMessage;+;chat999", now + 2000);
  assert.equal(confirmed.messages.length, 1);
  assert.equal(confirmed.messages[0].pending, false);

  // Once server returns the message: deduplicated cleanly
  const after = M.mergePendingMessages(
    [{ guid: "real-guid-1", text: "Heading over now", isFromMe: true, dateMs: now, senderName: "", attachments: [], reactions: [] }],
    pending,
    "iMessage;+;chat999",
    now + 3000
  );
  assert.equal(after.messages.length, 1);
  assert.equal(after.messages[0].guid, "real-guid-1");
  assert.equal(after.pending.length, 0);
});

test("collectMissingThumbGuids prioritizes newest images and skips cached/failed/non-images", () => {
  const msgs = [
    {
      guid: "m1",
      attachments: [
        { guid: "a-old", isImage: true, thumbPath: "" },
        { guid: "a-pdf", isImage: false, thumbPath: "" }
      ]
    },
    {
      guid: "m2",
      attachments: [
        { guid: "a-cached", isImage: true, thumbPath: "/tmp/c.png" },
        { guid: "a-known", isImage: true, thumbPath: "" },
        { guid: "a-failed", isImage: true, thumbPath: "" },
        { guid: "a-new", isImage: true, thumbPath: "" }
      ]
    }
  ];
  const out = Array.from(M.collectMissingThumbGuids(msgs, { "a-known": "/tmp/k.png" }, { "a-failed": true }, 10));
  assert.deepEqual(out, ["a-new", "a-old"]);
});

test("extractAuthCode detects real 2FA formats and rejects non-OTP numbers", () => {
  // Positive cases
  assert.equal(M.extractAuthCode("Your Apple Account code is: 482910. Do not share it with anyone."), "482910");
  assert.equal(M.extractAuthCode("G-123456 is your Google verification code."), "123456");
  assert.equal(M.extractAuthCode("Your verification code is 849-201"), "849201");
  assert.equal(M.extractAuthCode("Your security code is 849 201. It expires in 10 minutes."), "849201");
  assert.equal(M.extractAuthCode("482910 is your Instagram code. Don't share it."), "482910");
  assert.equal(M.extractAuthCode("123-456 is your Amazon OTP."), "123456");
  assert.equal(M.extractAuthCode("Use 839201 to verify your GitHub account."), "839201");
  assert.equal(M.extractAuthCode("Your code is 839201\n\n@github.com #839201"), "839201");
  assert.equal(M.extractAuthCode("Your 6-digit verification code is 482910"), "482910");
  assert.equal(M.extractAuthCode("Stripe: Your one-time verification code expires in 5 minutes: 774102"), "774102");
  assert.equal(M.extractAuthCode("Your verification code is A7B9K2."), "A7B9K2");
  assert.equal(M.extractAuthCode("482910"), "482910");
  assert.equal(M.extractAuthCode("123-456"), "123456");
  assert.equal(M.extractAuthCode("Security PIN: 4829"), "4829");

  // Negative cases (no false positives)
  assert.equal(M.extractAuthCode("Call me at (630) 555-0142 or +1 847-555-0199"), "");
  assert.equal(M.extractAuthCode("Meeting in 2026 at 14:30"), "");
  assert.equal(M.extractAuthCode("Total is $1234.56 for order #1234567890"), "");
  assert.equal(M.extractAuthCode("Check https://example.com/verify/482910"), "");
  assert.equal(M.extractAuthCode("See you at 1234 Main St"), "");
  assert.equal(M.extractAuthCode("2026"), "");
  assert.equal(M.extractAuthCode("1234"), "");
  assert.equal(M.extractAuthCode("Use promo code 554433 for 20% off"), "");
  assert.equal(M.extractAuthCode("My zip code is 60601"), "");
  assert.equal(M.extractAuthCode("Your verification code will expire soon."), "");
  assert.equal(M.extractAuthCode("Code: PLEASE"), "");
});

test("findLatestAuthCode and findLatestThreadAuthCode pick newest incoming non-stale code", () => {
  const now = 1797301000000;
  const chats = [
    { guid: "c1", title: "You", lastText: "Your code is 111111", lastFromMe: true, lastDateMs: now - 1000 },
    { guid: "c2", title: "OldBank", lastText: "Your OTP is 222222", lastFromMe: false, lastDateMs: now - 30 * 60 * 1000 },
    { guid: "c3", title: "Apple", lastText: "Your Apple Account code is: 482910.", lastFromMe: false, lastDateMs: now - 20000 },
    { guid: "c4", title: "GitHub", lastText: "Use 839201 to verify your GitHub account.", lastFromMe: false, lastDateMs: now - 5000 }
  ];
  const latest = M.findLatestAuthCode(chats, now, 15 * 60 * 1000);
  assert.deepEqual({ ...latest }, {
    code: "839201",
    chatGuid: "c4",
    title: "GitHub",
    dateMs: now - 5000
  });

  const msgs = [
    { guid: "m1", text: "Your code is 111222", isFromMe: false, dateMs: now - 60000 },
    { guid: "m2", text: "Your code is 333444", isFromMe: false, dateMs: now - 10000 },
    { guid: "m3", text: "Your code is 555666", isFromMe: true, dateMs: now - 5000 }
  ];
  assert.deepEqual({ ...M.findLatestThreadAuthCode(msgs) }, {
    code: "333444",
    messageGuid: "m2",
    dateMs: now - 10000
  });
});

test("extractLinks only accepts http/https, trims punctuation, and detects link-only messages", () => {
  assert.equal(M.isSafeHttpUrl("https://x.com/test?a=1"), true);
  assert.equal(M.isSafeHttpUrl("file:///etc/passwd"), false);
  assert.equal(M.isSafeHttpUrl("javascript:alert(1)"), false);

  const single = Array.from(M.extractLinks("https://x.com/thegambler1999/status/123?s=42"));
  assert.equal(single.length, 1);
  assert.equal(single[0].url, "https://x.com/thegambler1999/status/123?s=42");
  assert.equal(M.isSingleLinkMessage("https://x.com/thegambler1999/status/123?s=42", single), true);

  const mixed = Array.from(M.extractLinks("Check (https://example.com/path_(1).) and http://foo.bar/a, plus file:///tmp/x"));
  assert.equal(mixed.length, 2);
  assert.equal(mixed[0].url, "https://example.com/path_(1)");
  assert.equal(mixed[1].url, "http://foo.bar/a");
  assert.equal(M.isSingleLinkMessage("Check (https://example.com/path_(1).)", mixed), false);
});

test("parseContacts and filterSuggestions match names, phone digits, and multi-recipient tokens", () => {
  const contacts = Array.from(M.parseContacts(JSON.stringify({
    ok: true,
    contacts: [
      { handle: "+16305550142", name: "Alex", displayHandle: "(630) 555-0142" },
      { handle: "+18475550199", name: "Sam", displayHandle: "(847) 555-0199" }
    ]
  })));
  assert.equal(contacts.length, 2);
  const chats = [
    { guid: "iMessage;-;+16305550142", title: "Alex", subtitle: "(630) 555-0142", handle: "+16305550142" }
  ];
  const byDigits = Array.from(M.filterSuggestions("5550199", chats, contacts, 4));
  assert.equal(byDigits.length, 1);
  assert.equal(byDigits[0].handle, "+18475550199");

  // Comma-separated second recipient filters only on the trailing token
  const multi = Array.from(M.filterSuggestions("+16305550142, sam", chats, contacts, 4));
  assert.equal(multi.length, 1);
  assert.equal(multi[0].title, "Sam");
});

test("parseMessages normalizes inline replyTo and delivery/read receipts, and mergePendingMessages keeps replyTo", () => {
  const now = 1797300050000;
  const raw = JSON.stringify({
    ok: true,
    chatGuid: "iMessage;-;+16305550142",
    messages: [
      {
        guid: "m-reply",
        text: "Sounds great!",
        isFromMe: true,
        dateMs: now,
        dateDeliveredMs: now + 500,
        dateReadMs: now + 2000,
        senderName: "",
        attachments: [],
        reactions: [],
        replyTo: {
          guid: "m-orig",
          senderName: "Noah",
          text: "Dinner at 7?",
          isFromMe: false
        }
      }
    ]
  });
  const parsed = M.parseMessages(raw);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.messages[0].dateDeliveredMs, now + 500);
  assert.equal(parsed.messages[0].dateReadMs, now + 2000);
  assert.deepEqual(
    { ...parsed.messages[0].replyTo },
    { guid: "m-orig", senderName: "Noah", text: "Dinner at 7?", isFromMe: false }
  );

  assert.equal(
    M.receiptText(parsed.messages[0], now + 5000, null, "Read", "Read %1", "Delivered").startsWith("Read "),
    true
  );
  assert.equal(
    M.receiptText({ isFromMe: true, pending: false, dateDeliveredMs: now, dateReadMs: 0 }, now, null, "Read", "Read %1", "Delivered"),
    "Delivered"
  );
  assert.equal(
    M.receiptText({ isFromMe: true, pending: true, dateDeliveredMs: now, dateReadMs: now }, now, null, "Read", "Read %1", "Delivered"),
    ""
  );
  assert.equal(
    M.receiptText({ isFromMe: false, pending: false, dateDeliveredMs: now, dateReadMs: now }, now, null, "Read", "Read %1", "Delivered"),
    ""
  );

  const pending = [{
    localId: "p-reply-1",
    chatGuid: "iMessage;-;+16305550142",
    text: "On my way",
    filePath: "",
    fileName: "",
    fileSize: 0,
    isImage: false,
    replyTo: { guid: "m-orig", senderName: "Noah", text: "Dinner at 7?", isFromMe: false },
    sentAtMs: now,
    dateMs: now,
    confirmed: false,
    serverGuids: []
  }];
  const merged = M.mergePendingMessages([], pending, "iMessage;-;+16305550142", now + 100);
  assert.equal(merged.messages.length, 1);
  assert.equal(merged.messages[0].replyTo.guid, "m-orig");
  assert.equal(merged.messages[0].replyTo.text, "Dinner at 7?");
});

test("filterChats matches title, subtitle, phone digits, and preview text", () => {
  const chats = [
    { guid: "c1", title: "Home Lab", subtitle: "4 people", handle: "", lastText: "Fresh desk setup" },
    { guid: "c2", title: "Bike Shop", subtitle: "(312) 555-0188", handle: "+13125550188", lastText: "Wheel true is done" },
    { guid: "c3", title: "Mom", subtitle: "(312) 555-0142", handle: "+13125550142", lastText: "Sunday dinner at 6?" }
  ];
  assert.equal(M.filterChats(chats, "").length, 3);
  assert.deepEqual(Array.from(M.filterChats(chats, "bike")).map((c) => c.guid), ["c2"]);
  assert.deepEqual(Array.from(M.filterChats(chats, "dinner")).map((c) => c.guid), ["c3"]);
  assert.deepEqual(Array.from(M.filterChats(chats, "5550188")).map((c) => c.guid), ["c2"]);
  assert.equal(M.filterChats(chats, "nonexistent").length, 0);
});

test("LRU cache helpers bound messageCache and thumbPaths and promote on access", () => {
  const cache = M.createLruCache(3);
  M.cacheSet(cache, "c1", [{ guid: "m1" }]);
  M.cacheSet(cache, "c2", [{ guid: "m2" }]);
  M.cacheSet(cache, "c3", [{ guid: "m3" }]);
  // Touch c1 so c2 becomes the oldest (LRU)
  assert.equal(M.cacheGet(cache, "c1")[0].guid, "m1");
  M.cacheSet(cache, "c4", [{ guid: "m4" }]);
  assert.equal(Object.keys(cache.entries).length, 3);
  assert.equal(M.cacheGet(cache, "c2"), undefined);
  assert.equal(M.cacheGet(cache, "c1")[0].guid, "m1");
  assert.equal(M.cacheGet(cache, "c4")[0].guid, "m4");

  // Default cap bounds 50 chats to MAX_CACHED_CHATS (16)
  const big = M.createLruCache(M.MAX_CACHED_CHATS);
  for (let i = 0; i < 50; i++)
    M.cacheSet(big, `chat-${i}`, [{ guid: `m-${i}` }]);
  assert.equal(Object.keys(big.entries).length, M.MAX_CACHED_CHATS);
  assert.equal(M.cacheGet(big, "chat-0"), undefined);
  assert.equal(M.cacheGet(big, "chat-49")[0].guid, "m-49");

  // cachePutMap bounds thumbPaths and avoids churn on identical updates
  const r1 = M.cachePutMap({}, [], { a: "/tmp/a.png", b: "/tmp/b.png", c: "/tmp/c.png" }, 3);
  assert.equal(r1.changed, true);
  assert.equal(Object.keys(r1.map).length, 3);
  const rNoop = M.cachePutMap(r1.map, r1.order, { a: "/tmp/a.png" }, 3);
  assert.equal(rNoop.changed, false);
  assert.equal(rNoop.map, r1.map);
  // Since 'a' was touched, inserting 'd' evicts 'b'
  const r2 = M.cachePutMap(rNoop.map, rNoop.order, { d: "/tmp/d.png" }, 3);
  assert.equal(r2.changed, true);
  assert.equal(r2.map.b, undefined);
  assert.equal(r2.map.a, "/tmp/a.png");
  assert.equal(r2.map.d, "/tmp/d.png");
});

test("chatsEqual, messagesEqual, formatTimestampHeader, and zero-copy fast paths", () => {
  const chatsA = [{
    guid: "c1", title: "Mom", subtitle: "(312) 555-0142", handle: "+13125550142",
    isGroup: false, participantCount: 1, lastText: "Hi", lastDateMs: 1000, lastFromMe: false, unread: false
  }];
  const chatsB = [{ ...chatsA[0] }];
  assert.equal(M.chatsEqual(chatsA, chatsB), true);
  chatsB[0].unread = true;
  assert.equal(M.chatsEqual(chatsA, chatsB), false);

  const msgsA = [{
    guid: "m1", text: "Hello", isFromMe: true, dateMs: 1000, dateDeliveredMs: 1100, dateReadMs: 0,
    senderName: "", attachments: [{ guid: "a1", name: "p.png", mimeType: "image/png", totalBytes: 10, isImage: true, kind: "image", thumbPath: "" }],
    reactions: [{ type: "like", count: 1, fromMe: false, senders: ["Mom"], emoji: "" }],
    replyTo: null, pending: false
  }];
  const msgsB = JSON.parse(JSON.stringify(msgsA));
  assert.equal(M.messagesEqual(msgsA, msgsB), true);
  msgsB[0].dateReadMs = 1200;
  assert.equal(M.messagesEqual(msgsA, msgsB), false);
  msgsB[0].dateReadMs = 0;
  msgsB[0].reactions[0].count = 2;
  assert.equal(M.messagesEqual(msgsA, msgsB), false);

  // Zero-copy fast paths when no pending items target this chat
  const mergedEmpty = M.mergePendingMessages(msgsA, [], "c1", 2000);
  assert.equal(mergedEmpty.messages, msgsA);
  const reactsOther = M.applyPendingReactions(msgsA, [{ localId: "r1", chatGuid: "other", messageGuid: "m1", reaction: "love", removed: false, sentAtMs: 1500 }], "c1", 2000, "You");
  assert.equal(reactsOther.messages, msgsA);

  const hdr = M.formatTimestampHeader(1797300000000, 1797300000000, null);
  assert.ok(hdr.length > 0);
});

test("nextUnreadIndex finds the next unread thread with wraparound", () => {
  const chats = [
    { guid: "a", unread: false },
    { guid: "b", unread: true },
    { guid: "c", unread: false },
    { guid: "d", unread: true }
  ];
  assert.equal(M.nextUnreadIndex(chats, 0), 1);
  assert.equal(M.nextUnreadIndex(chats, 2), 3);
  assert.equal(M.nextUnreadIndex(chats, 4), 1); // wraps to start
  assert.equal(M.nextUnreadIndex(chats, -3), 1);
  assert.equal(M.nextUnreadIndex([{ guid: "x", unread: false }], 0), -1);
  assert.equal(M.nextUnreadIndex([], 0), -1);
});

test("IMessage.qml process guards, send timeout, and inbox shortcuts", () => {
  const qml = fs.readFileSync(path.join(repoRoot, "IMessage.qml"), "utf8");
  const blockFrom = (start) => {
    const open = qml.indexOf("{", start);
    let depth = 0;
    for (let i = open; i < qml.length; i++) {
      if (qml[i] === "{") depth++;
      else if (qml[i] === "}") {
        depth--;
        if (depth === 0) return qml.slice(start, i + 1);
      }
    }
    throw new Error("Unclosed QML block");
  };
  const blockFor = (marker) => {
    const at = qml.indexOf(marker);
    assert.ok(at >= 0, `Missing ${marker}`);
    return blockFrom(at);
  };

  // Bridge send worst case is 150s (120s upload + 30s text); QML must wait longer.
  const timeoutBlock = blockFor("id: sendTimeout");
  assert.match(timeoutBlock, /interval:\s*155\s*\*\s*1000/);

  for (const id of ["chatsProcess", "sendProcess", "reactProcess", "newChatProcess"]) {
    const idAt = qml.indexOf(`id: ${id}`);
    assert.ok(idAt >= 0, `Missing process ${id}`);
    const block = blockFrom(qml.lastIndexOf("Process {", idAt));
    assert.match(block, /property int nextGen:\s*0/, `${id} needs nextGen`);
    assert.match(block, /property int activeGen:\s*0/, `${id} needs activeGen`);
    assert.match(block, /onStarted:\s*function/, `${id} must latch activeGen onStarted`);
    assert.match(block, /activeGen !== panel\.\w+Generation/, `${id} onExited must ignore stale runs`);
  }

  assert.match(qml, /function focusInboxSearch\(/);
  assert.match(qml, /function jumpToNextUnread\(/);
  assert.match(qml, /onTextKey:\s*function \(text, modifiers\)/);
  assert.match(qml, /M\.nextUnreadIndex\(/);
  assert.match(qml, /function copyCode\(\): string/);
  assert.match(qml, /M\.extractAuthCode\(/);
  assert.match(qml, /M\.findLatestAuthCode\(/);
});

test("IMessage.qml safety audit: PlainText on every Text, neutralized tooltips, no shell commands", () => {
  const qml = fs.readFileSync(path.join(repoRoot, "IMessage.qml"), "utf8");

  // Every Text { ... } block must declare textFormat: Text.PlainText
  const textBlocks = [...qml.matchAll(/\bText\s*\{/g)];
  assert.ok(textBlocks.length >= 10, "Expected multiple Text elements in IMessage.qml");
  for (const match of textBlocks) {
    const start = match.index;
    let depth = 0;
    let end = start;
    for (let i = start; i < qml.length; i++) {
      if (qml[i] === "{") depth++;
      else if (qml[i] === "}") {
        depth--;
        if (depth === 0) {
          end = i;
          break;
        }
      }
    }
    const block = qml.slice(start, end + 1);
    assert.match(block, /textFormat:\s*Text\.PlainText/, `Missing Text.PlainText in:\n${block.slice(0, 200)}`);
  }

  // Every tooltipText binding must go through M.neutralize or panel.barTooltip (which neutralizes)
  const tooltips = [...qml.matchAll(/tooltipText:\s*([^\n]+)/g)];
  assert.ok(tooltips.length >= 5, "Expected tooltips on action buttons");
  for (const [, expr] of tooltips) {
    assert.ok(
      expr.includes("M.neutralize(") || expr.includes("panel.barTooltip"),
      `Un-neutralized tooltipText: ${expr}`
    );
  }

  // Every PanelToolTip { ... } block must neutralize its text binding
  const panelTips = [...qml.matchAll(/\bPanelToolTip\s*\{/g)];
  for (const match of panelTips) {
    const start = match.index;
    let depth = 0;
    let end = start;
    for (let i = start; i < qml.length; i++) {
      if (qml[i] === "{") depth++;
      else if (qml[i] === "}") {
        depth--;
        if (depth === 0) {
          end = i;
          break;
        }
      }
    }
    const block = qml.slice(start, end + 1);
    assert.match(block, /text:\s*M\.neutralize\(/, `Un-neutralized PanelToolTip in:\n${block}`);
  }

  // Never invoke a shell from QML
  assert.doesNotMatch(qml, /\["(bash|sh)"/);
});
