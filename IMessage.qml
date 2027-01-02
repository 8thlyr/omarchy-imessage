import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "IMessage.js" as M

// Recent iMessage conversations in the Omarchy bar: click to drop down the 10
// latest threads, open any thread to read messages and inline images, reply,
// and attach an image from disk or the Wayland clipboard. All BlueBubbles HTTP
// calls run inside bridge.py with argv arrays so secrets never enter QML.
Panel {
  id: panel

  moduleName: "8thlyr.imessage"
  ipcTarget: "8thlyr.imessage"
  manageIpc: false

  implicitWidth: barButton.implicitWidth
  implicitHeight: barButton.implicitHeight

  // Material Design Icons in the bar's Nerd Font (monochrome, theme-tinted).
  readonly property string idleGlyph: "󰍩"
  readonly property string unreadGlyph: "󰭺"
  readonly property string groupGlyph: "󰡉"
  readonly property string refreshGlyph: "󰑐"
  readonly property string backGlyph: "󰁍"
  readonly property string attachGlyph: "󰡼"
  readonly property string copyGlyph: "󰆏"
  readonly property string keyGlyph: "󰌋"
  readonly property string pasteGlyph: "󰆒"
  readonly property string sendGlyph: "󰒊"
  readonly property string closeGlyph: "󰅖"
  readonly property string fileGlyph: "󰏢"
  readonly property string imageGlyph: "󰋩"
  readonly property string videoGlyph: "󰕧"
  readonly property string audioGlyph: "󰎇"
  readonly property string docGlyph: "󰧮"
  readonly property string linkGlyph: "󰏌"
  readonly property string renameGlyph: "󰏫"
  readonly property string checkGlyph: "✓"
  readonly property string bellGlyph: "󰂚"
  readonly property string bellOffGlyph: "󰂛"
  readonly property string composeGlyph: "󰤌"
  readonly property string contactsGlyph: "󰛋"
  readonly property string searchGlyph: "󰍉"
  readonly property string replyGlyph: "󰑚"
  readonly property string reactGlyph: "󰇵"
  readonly property string heartGlyph: "󰋑"
  readonly property string thumbUpGlyph: "󰔓"
  readonly property string thumbDownGlyph: "󰔑"
  readonly property var tapbackTypes: ["love", "like", "dislike", "laugh", "emphasize", "question"]

  readonly property string bridgePath: decodeURIComponent(String(Qt.resolvedUrl("bridge.py")).replace(/^file:\/\//, ""))
  readonly property int chatLimit: 15
  readonly property int messageLimit: 30
  readonly property int refetchAfterMs: 5 * 1000
  readonly property bool notificationsAllowed: panel.setting("notifications", true) !== false
  readonly property bool autoCopy2fa: panel.setting("autoCopy2fa", false) === true
  readonly property int pollIntervalMs: Math.max(5, Number(panel.setting("pollIntervalSec", 15)) || 15) * 1000

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property var dateLocale: Qt.locale(Commons.I18n.formatLocale)

  property var chats: []
  property var contacts: []
  property int unreadCount: 0
  property bool muted: false
  property bool _mutedLoaded: false
  property bool composeMode: false
  property string composeService: "iMessage"
  property var activeChat: null
  property var serverMessages: []
  property var pendingMessages: []
  property var pendingReactions: []
  property var messages: []
  property var messageCache: M.createLruCache(M.MAX_CACHED_CHATS)
  property var thumbPaths: ({})
  property var _thumbOrder: []
  property var _pendingThumbUpdates: ({})
  property var _pendingThumbFailed: ({})
  property var thumbFailed: ({})
  property var _activeSend: null
  property var _activeReact: null
  property int _postSendAttempts: 0
  property bool _stickyBottom: true
  property string reactingMessageGuid: ""
  property var replyingTo: null
  property string highlightedMessageGuid: ""
  property bool inboxSearchOpen: false
  property string inboxFilter: ""
  property int composeSuggestionIndex: 0
  property string _thumbsChatGuid: ""
  property var _thumbsInFlight: ({})

  property bool fetchingChats: false
  property bool fetchingMessages: false
  property int chatsGeneration: 0
  property int messagesGeneration: 0
  property int thumbsGeneration: 0
  property int sendGeneration: 0
  property int reactGeneration: 0
  property int newChatGeneration: 0
  property int composeSession: 0
  property bool sending: false
  property bool reacting: false
  property bool openingAttachment: false
  property bool filePicking: false
  property bool importingContacts: false
  property bool pasting: false
  property bool renaming: false
  property bool savingAlias: false

  property var stagedFile: null
  property double chatsFetchedAt: 0
  property double nowMs: Date.now()
  property string errorText: ""
  property string noticeText: ""
  property string copiedCode: ""
  property int cursor: 0
  property bool cursorActive: false
  // Used by omarchy agent look plugin to inspect states without editing QML.
  property string previewState: ""
  property string previewPhotoPath: ""

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  readonly property string barTooltip: {
    if (panel.unreadCount <= 0)
      return M.neutralize(strings.t("bar.tooltipEmpty"));
    return M.neutralize(strings.tn("bar.tooltipCount", panel.unreadCount)
      .arg(Commons.I18n.formatNumber(panel.unreadCount)));
  }

  readonly property string heroMeta: {
    if (panel.unreadCount > 0) {
      return strings.tn("hero.metaUnread", panel.unreadCount)
        .arg(Commons.I18n.formatNumber(panel.unreadCount))
        .arg(Commons.I18n.formatNumber(panel.chats.length));
    }
    return strings.tn("hero.meta", panel.chats.length)
      .arg(Commons.I18n.formatNumber(panel.chats.length));
  }

  readonly property bool canSend: !panel.sending
    && panel.activeChat !== null
    && (String(composerField.text || "").trim() !== "" || panel.stagedFile !== null)

  readonly property bool canSendNew: !panel.sending
    && panel.composeMode
    && String(composeToField.text || "").trim() !== ""
    && (String(composeMsgField.text || "").trim() !== "" || panel.stagedFile !== null)

  readonly property var composeSuggestions: panel.composeMode
    ? M.filterSuggestions(composeToField.text, panel.chats, panel.contacts, 4)
    : []

  readonly property var latestAuthCode: M.findLatestAuthCode(panel.chats, panel.nowMs, 15 * 60 * 1000)
  readonly property var activeThreadAuthCode: panel.activeChat ? M.findLatestThreadAuthCode(panel.messages) : null

  readonly property var filteredChats: M.filterChats(panel.chats, panel.inboxFilter)

  // --- error mapping -------------------------------------------------------

  function attachmentGlyph(att) {
    var k = M.attachmentKind(att);
    if (k === "video") return panel.videoGlyph;
    if (k === "audio") return panel.audioGlyph;
    if (k === "document") return panel.docGlyph;
    if (k === "image") return panel.imageGlyph;
    return panel.fileGlyph;
  }

  function tapbackGlyph(rtype, emoji) {
    var t = String(rtype || "").toLowerCase();
    if (t === "love") return panel.heartGlyph;
    if (t === "like") return panel.thumbUpGlyph;
    if (t === "dislike") return panel.thumbDownGlyph;
    if (t === "laugh") return "HA";
    if (t === "emphasize") return "!!";
    if (t === "question") return "?";
    if (t === "emoji") return String(emoji || "");
    return "";
  }

  function tapbackIsTextMark(rtype) {
    var t = String(rtype || "").toLowerCase();
    return t === "laugh" || t === "emphasize" || t === "question";
  }

  function tapbackActionLabel(rtype) {
    var t = String(rtype || "").toLowerCase();
    if (t === "love") return strings.t("tapback.love");
    if (t === "like") return strings.t("tapback.like");
    if (t === "dislike") return strings.t("tapback.dislike");
    if (t === "laugh") return strings.t("tapback.laugh");
    if (t === "emphasize") return strings.t("tapback.emphasize");
    if (t === "question") return strings.t("tapback.question");
    return strings.t("tapback.reacted");
  }

  function tapbackPastLabel(rtype) {
    var t = String(rtype || "").toLowerCase();
    if (t === "love") return strings.t("tapback.loved");
    if (t === "like") return strings.t("tapback.liked");
    if (t === "dislike") return strings.t("tapback.disliked");
    if (t === "laugh") return strings.t("tapback.laughed");
    if (t === "emphasize") return strings.t("tapback.emphasized");
    if (t === "question") return strings.t("tapback.questioned");
    return strings.t("tapback.reacted");
  }

  function errorMessage(code, detail) {
    var c = String(code || "network");
    var d = String(detail || "").replace(/\s+/g, " ").trim().slice(0, 180);
    if (c === "config") return strings.t("error.config");
    if (c === "auth") return strings.t("error.auth");
    if (c === "timeout") return strings.t("error.timeout");
    if (c === "oversized") return strings.t("error.oversized");
    if (c === "unreadable") return strings.t("error.unreadable");
    if (c === "file") return d !== "" ? d : strings.t("error.file");
    if (c === "picker") return strings.t("error.picker");
    if (c === "clipboard") return d !== "" ? d : strings.t("error.clipboard");
    if (c === "prefs") return strings.t("error.prefs");
    if (c === "newChat" || c === "args") return d !== "" ? d : strings.t("error.newChat");
    if (c === "http") return d !== "" ? (strings.t("error.http") + " (" + d + ")") : strings.t("error.http");
    return strings.t("error.network");
  }

  function showNotice(text) {
    if (!panel.opened)
      return;
    panel.noticeText = String(text || "");
    if (panel.noticeText !== "")
      noticeTimer.restart();
  }

  // --- chat list fetching --------------------------------------------------

  function updateNowMs(force) {
    var now = Date.now();
    if (force || panel.nowMs <= 0 || (now - panel.nowMs) >= 60000)
      panel.nowMs = now;
  }

  function refreshChats(force) {
    if (panel.previewState !== "")
      return;
    if (panel.fetchingChats)
      return;
    if (!force && panel.chatsFetchedAt > 0 && (Date.now() - panel.chatsFetchedAt) < panel.refetchAfterMs)
      return;
    panel.fetchingChats = true;
    panel.updateNowMs(false);
    panel.chatsGeneration++;
    chatsProcess.nextGen = panel.chatsGeneration;
    chatsTimeout.restart();
    var args = ["python3", panel.bridgePath, "chats", "--limit", String(panel.chatLimit)];
    if (panel.notificationsAllowed && !panel.muted) {
      args.push("--notify");
      if (panel.autoCopy2fa)
        args.push("--auto-copy-2fa");
    }
    if (panel.opened && panel.activeChat && panel.activeChat.guid)
      args.push("--active-chat", String(panel.activeChat.guid));
    chatsProcess.command = args;
    chatsProcess.running = true;
  }

  function toggleMuted() {
    if (muteProcess.running)
      return;
    var nextMuted = !panel.muted;
    muteProcess.prevMuted = panel.muted;
    panel.muted = nextMuted;
    panel._mutedLoaded = true;
    muteProcess.command = ["python3", panel.bridgePath, "set-muted", nextMuted ? "true" : "false"];
    muteProcess.running = true;
  }

  function applyChatsPayload(raw) {
    panel.fetchingChats = false;
    chatsTimeout.stop();
    var parsed;
    try {
      parsed = M.parseChats(raw);
    } catch (err) {
      panel.errorText = String(err.message).indexOf("oversized") >= 0
        ? strings.t("error.oversized")
        : strings.t("error.unreadable");
      return;
    }
    if (!parsed.ok) {
      panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
      return;
    }
    panel.errorText = "";
    var nextChats = parsed.chats.slice();
    var nextUnread = parsed.unreadCount;
    var activeLatestLoadedMs = 0;
    if (panel.opened && panel.activeChat && panel.activeChat.guid) {
      for (var m = 0; m < panel.serverMessages.length; m++) {
        var dm = Number(panel.serverMessages[m].dateMs) || 0;
        if (dm > activeLatestLoadedMs)
          activeLatestLoadedMs = dm;
      }
    }

    var shouldRefreshActive = false;
    var nextActiveChat = panel.activeChat;
    if (panel.activeChat) {
      for (var i = 0; i < nextChats.length; i++) {
        if (nextChats[i].guid === panel.activeChat.guid) {
          var rowChat = nextChats[i];
          if (panel.opened && activeLatestLoadedMs > 0) {
            if (rowChat.lastDateMs <= activeLatestLoadedMs && rowChat.unread) {
              rowChat = Object.assign({}, rowChat, { unread: false });
              nextChats[i] = rowChat;
              nextUnread = Math.max(0, nextUnread - 1);
            } else if (rowChat.lastDateMs > activeLatestLoadedMs && !panel.sending) {
              shouldRefreshActive = true;
            }
          }
          nextActiveChat = rowChat;
          break;
        }
      }
    }

    if (nextActiveChat && (!panel.activeChat || !M.chatsEqual([panel.activeChat], [nextActiveChat])))
      panel.activeChat = nextActiveChat;
    if (!M.chatsEqual(panel.chats, nextChats))
      panel.chats = nextChats;
    if (panel.unreadCount !== nextUnread)
      panel.unreadCount = nextUnread;
    if (!panel._mutedLoaded && !muteProcess.running) {
      panel.muted = parsed.muted === true;
      panel._mutedLoaded = true;
    }
    panel.chatsFetchedAt = Date.now();
    panel.updateNowMs(false);
    panel.cursor = Math.max(0, Math.min(panel.cursor, Math.max(0, panel.filteredChats.length - 1)));
    if (shouldRefreshActive)
      panel.refreshMessages(false);
  }

  function rebuildThreadMessages() {
    if (!panel.activeChat || !panel.activeChat.guid) {
      if (panel.messages.length > 0)
        panel.messages = [];
      return;
    }
    var now = Date.now();
    var merged = M.mergePendingMessages(
      panel.serverMessages,
      panel.pendingMessages,
      panel.activeChat.guid,
      now
    );
    var withReacts = M.applyPendingReactions(
      merged.messages,
      panel.pendingReactions,
      panel.activeChat.guid,
      now,
      strings.t("tapback.you")
    );
    if (!M.messagesEqual(panel.messages, withReacts.messages))
      panel.messages = withReacts.messages;
    if (merged.pending !== panel.pendingMessages)
      panel.pendingMessages = merged.pending;
    if (withReacts.pendingReactions !== panel.pendingReactions)
      panel.pendingReactions = withReacts.pendingReactions;
  }

  function toggleReactionPicker(messageGuid) {
    var g = String(messageGuid || "");
    if (g === "")
      return;
    panel.reactingMessageGuid = (panel.reactingMessageGuid === g ? "" : g);
  }

  function removePendingReaction(localId) {
    var next = [];
    for (var i = 0; i < panel.pendingReactions.length; i++) {
      if (panel.pendingReactions[i].localId !== localId)
        next.push(panel.pendingReactions[i]);
    }
    panel.pendingReactions = next;
    panel.rebuildThreadMessages();
  }

  function confirmPendingReaction(localId) {
    var next = [];
    for (var i = 0; i < panel.pendingReactions.length; i++) {
      var item = panel.pendingReactions[i];
      if (item.localId === localId)
        next.push(Object.assign({}, item, { confirmed: true }));
      else
        next.push(item);
    }
    panel.pendingReactions = next;
    panel.rebuildThreadMessages();
  }

  function sendReaction(msg, reactionType) {
    if (!panel.activeChat || !panel.activeChat.guid || !msg || !msg.guid || msg.pending === true)
      return;
    var rtype = String(reactionType || "").toLowerCase();
    if (panel.tapbackTypes.indexOf(rtype) < 0)
      return;
    if (panel.reacting && panel.previewState === "")
      return;

    var currentMine = M.userReactionType(msg.reactions);
    var remove = (currentMine === rtype);
    var now = Date.now();
    var localId = "react-" + now + "-" + Math.floor(Math.random() * 10000);
    var chatGuid = String(panel.activeChat.guid);
    var msgGuid = String(msg.guid);

    panel.reactingMessageGuid = "";
    panel.errorText = "";

    var nextPending = [];
    for (var i = 0; i < panel.pendingReactions.length; i++) {
      var p = panel.pendingReactions[i];
      if (!(p.chatGuid === chatGuid && p.messageGuid === msgGuid))
        nextPending.push(p);
    }
    var pendingItem = {
      localId: localId,
      chatGuid: chatGuid,
      messageGuid: msgGuid,
      reaction: rtype,
      removed: remove,
      sentAtMs: now,
      confirmed: panel.previewState !== ""
    };
    nextPending.push(pendingItem);
    panel.pendingReactions = nextPending;
    panel.rebuildThreadMessages();

    if (panel.previewState !== "")
      return;

    panel.reacting = true;
    panel._activeReact = pendingItem;
    panel.reactGeneration++;
    reactProcess.nextGen = panel.reactGeneration;
    reactTimeout.restart();
    var args = [
      "python3",
      panel.bridgePath,
      "react",
      chatGuid,
      msgGuid,
      rtype
    ];
    if (remove)
      args.push("--remove");
    reactProcess.command = args;
    reactProcess.running = true;
  }

  // --- inline reply & thread navigation ------------------------------------

  function startReply(msg) {
    if (!msg || !msg.guid || msg.pending === true)
      return;
    var snippet = String(msg.text || "").trim();
    if (snippet === "" && Array.isArray(msg.attachments) && msg.attachments.length > 0) {
      var att = msg.attachments[0];
      var kind = M.attachmentKind(att);
      if (kind === "image")
        snippet = "[Image]";
      else if (kind === "video")
        snippet = "[Video]";
      else
        snippet = "[" + String(att.name || "Attachment") + "]";
    }
    var sender = msg.isFromMe === true
      ? strings.t("reply.you")
      : (String(msg.senderName || "").trim() || (panel.activeChat ? String(panel.activeChat.title || "") : ""));
    panel.replyingTo = {
      guid: String(msg.guid),
      senderName: sender || strings.t("reply.you"),
      text: snippet || "Message",
      isFromMe: msg.isFromMe === true
    };
    panel.reactingMessageGuid = "";
    Qt.callLater(function () {
      composerField.forceActiveFocus();
    });
  }

  function jumpToMessage(guid) {
    var target = String(guid || "").trim();
    if (target === "" || !threadFlick || !msgRepeater)
      return;
    var foundIdx = -1;
    for (var i = 0; i < panel.messages.length; i++) {
      if (panel.messages[i] && panel.messages[i].guid === target) {
        foundIdx = i;
        break;
      }
    }
    if (foundIdx < 0 || foundIdx >= msgRepeater.count)
      return;
    var row = msgRepeater.itemAt(foundIdx);
    if (!row)
      return;
    var top = row.mapToItem(threadFlick.contentItem, 0, 0).y;
    var desired = Math.max(0, top - Math.round((threadFlick.height - row.height) / 2));
    var maxY = Math.max(0, threadFlick.contentHeight - threadFlick.height);
    threadFlick.contentY = Math.min(maxY, desired);
    panel.highlightedMessageGuid = target;
    highlightTimer.restart();
  }

  function scrollThreadBy(delta) {
    if (!threadFlick)
      return;
    var maxY = Math.max(0, threadFlick.contentHeight - threadFlick.height);
    threadFlick.contentY = Math.max(0, Math.min(maxY, threadFlick.contentY + delta));
  }

  function toggleInboxSearch() {
    if (panel.inboxSearchOpen) {
      panel.inboxSearchOpen = false;
      panel.inboxFilter = "";
      inboxFilterField.text = "";
      panel.cursor = 0;
      Qt.callLater(function () {
        keys.forceActiveFocus();
      });
    } else {
      panel.inboxSearchOpen = true;
      panel.cursorActive = true;
      panel.cursor = 0;
      Qt.callLater(function () {
        inboxFilterField.forceActiveFocus();
      });
    }
  }

  // Ctrl+K (or /): open and focus the inbox search field from anywhere in the inbox.
  function focusInboxSearch() {
    if (panel.composeMode || panel.activeChat)
      return;
    if (!panel.inboxSearchOpen) {
      panel.inboxSearchOpen = true;
      panel.cursorActive = true;
      panel.cursor = 0;
    }
    Qt.callLater(function () {
      inboxFilterField.forceActiveFocus();
    });
  }

  // Alt+U / Ctrl+U: jump to the next unread thread in the current inbox view.
  function jumpToNextUnread() {
    if (panel.composeMode || panel.activeChat)
      return;
    var list = panel.filteredChats;
    if (!list || list.length === 0)
      return;
    var start = 0;
    if (panel.cursorActive && panel.cursor >= 0 && panel.cursor < list.length)
      start = panel.cursor + 1;
    var foundIdx = M.nextUnreadIndex(list, start);
    if (foundIdx < 0)
      return;
    panel.cursor = foundIdx;
    panel.cursorActive = true;
    panel.openChat(list[foundIdx]);
  }

  // --- thread fetching & navigation ----------------------------------------

  // Invalidate callbacks before stopping the readers. Inbox notifications and
  // user-initiated writes have their own lifetimes, independent of the popup.
  function stopThreadWork() {
    noticeTimer.stop();
    highlightTimer.stop();
    panel.noticeText = "";
    panel.highlightedMessageGuid = "";
    panel.reactingMessageGuid = "";
    postSendRefreshTimer.stop();
    messagesTimeout.stop();
    thumbFlushTimer.stop();
    panel.messagesGeneration++;
    panel.thumbsGeneration++;
    if (messagesProcess.running)
      messagesProcess.running = false;
    if (thumbsProcess.running)
      thumbsProcess.running = false;
    panel.fetchingMessages = false;
    panel._thumbsChatGuid = "";
    panel._thumbsInFlight = ({});
    panel._pendingThumbUpdates = ({});
    panel._pendingThumbFailed = ({});
    panel.thumbFailed = ({});
  }

  function openChat(chat) {
    if (!chat || !chat.guid)
      return;
    panel.stopThreadWork();
    panel.composeMode = false;
    panel.activeChat = chat;
    panel.renaming = false;
    panel.replyingTo = null;
    panel.errorText = "";
    panel.stagedFile = null;
    composerField.text = "";

    // Show cached messages immediately (touching LRU entry) while fetching fresh ones
    var cached = M.cacheGet(panel.messageCache, chat.guid);
    panel.serverMessages = Array.isArray(cached) ? cached : [];
    panel._stickyBottom = true;
    panel.rebuildThreadMessages();
    panel.scrollThreadToBottom();
    panel.refreshMessages(true);
    panel.fetchMissingThumbs();

    Qt.callLater(function () {
      composerField.forceActiveFocus();
    });
  }

  function openChatByGuid(chatGuid) {
    var guid = String(chatGuid || "").trim();
    if (guid === "") {
      panel.open();
      return;
    }
    if (panel.activeChat && panel.activeChat.guid === guid && !panel.composeMode) {
      panel.open();
      panel.refreshMessages(false);
      Qt.callLater(function () {
        composerField.forceActiveFocus();
      });
      return;
    }
    var found = null;
    for (var i = 0; i < panel.chats.length; i++) {
      if (panel.chats[i].guid === guid) {
        found = panel.chats[i];
        break;
      }
    }
    if (!found) {
      found = {
        index: 0,
        guid: guid,
        title: "Messages",
        subtitle: "",
        handle: "",
        isGroup: guid.indexOf(";+;") >= 0,
        participantCount: 0,
        lastText: "",
        lastDateMs: 0,
        lastFromMe: false,
        unread: false
      };
      panel.refreshChats(true);
    }
    panel.openChat(found);
    panel.open();
  }

  function startCompose() {
    panel.stopThreadWork();
    panel.activeChat = null;
    panel.composeMode = true;
    panel.composeSession++;
    panel.composeService = "iMessage";
    panel.composeSuggestionIndex = 0;
    panel.renaming = false;
    panel.replyingTo = null;
    panel.errorText = "";
    panel.stagedFile = null;
    composeToField.text = "";
    composeMsgField.text = "";
    if (!contactsProcess.running) {
      contactsProcess.command = ["python3", panel.bridgePath, "contacts"];
      contactsProcess.running = true;
    }
    Qt.callLater(function () {
      composeToField.forceActiveFocus();
    });
  }

  function applySuggestion(s) {
    if (!s)
      return;
    var raw = String(composeToField.text || "");
    if (s.kind === "chat" && s.chat && raw.indexOf(",") < 0 && raw.indexOf(";") < 0) {
      panel.openChat(s.chat);
      return;
    }
    var handle = String(s.handle || "");
    if (handle === "")
      return;
    var lastSep = Math.max(raw.lastIndexOf(","), raw.lastIndexOf(";"));
    if (lastSep >= 0)
      composeToField.text = raw.slice(0, lastSep + 1) + " " + handle;
    else
      composeToField.text = handle;
    Qt.callLater(function () {
      composeMsgField.forceActiveFocus();
    });
  }

  function sendNewChat() {
    if (!panel.canSendNew)
      return;
    var toText = String(composeToField.text || "").trim();
    var msgText = String(composeMsgField.text || "").trim();
    var fileObj = panel.stagedFile;
    var filePath = fileObj ? String(fileObj.path || "") : "";
    if (toText === "" || (msgText === "" && filePath === ""))
      return;

    panel.sending = true;
    panel.errorText = "";
    panel.noticeText = "";
    panel.newChatGeneration++;
    newChatProcess.nextGen = panel.newChatGeneration;
    newChatProcess.composeSession = panel.composeSession;
    sendTimeout.restart();
    newChatProcess.command = [
      "python3",
      panel.bridgePath,
      "new-chat",
      "--to=" + toText,
      "--text=" + msgText,
      "--file=" + filePath,
      "--service=" + panel.composeService
    ];
    newChatProcess.running = true;
  }

  function backToInbox() {
    panel.stopThreadWork();
    panel.activeChat = null;
    panel.composeMode = false;
    panel.composeSession++;
    panel.renaming = false;
    panel.replyingTo = null;
    panel.stagedFile = null;
    panel.errorText = "";
    panel.refreshChats(true);
    Qt.callLater(function () {
      if (panel.inboxSearchOpen)
        inboxFilterField.forceActiveFocus();
      else
        keys.forceActiveFocus();
    });
  }

  function refreshMessages(scrollAfter) {
    if (!panel.opened || panel.previewState !== "")
      return;
    if (!panel.activeChat || !panel.activeChat.guid)
      return;
    if (panel.fetchingMessages)
      return;
    panel.fetchingMessages = true;
    panel._pendingScrollBottom = !!scrollAfter;
    panel.messagesGeneration++;
    messagesProcess.nextGen = panel.messagesGeneration;
    messagesProcess.nextChatGuid = panel.activeChat.guid;
    messagesTimeout.restart();
    messagesProcess.command = [
      "python3",
      panel.bridgePath,
      "messages",
      panel.activeChat.guid,
      "--limit",
      String(panel.messageLimit)
    ];
    messagesProcess.running = true;
  }

  property bool _pendingScrollBottom: false

  function applyMessagesPayload(raw, chatGuid, gen) {
    if (gen !== panel.messagesGeneration)
      return;
    if (!panel.activeChat || chatGuid !== panel.activeChat.guid)
      return;
    panel.fetchingMessages = false;
    messagesTimeout.stop();
    var parsed;
    try {
      parsed = M.parseMessages(raw);
    } catch (err) {
      panel.errorText = String(err.message).indexOf("oversized") >= 0
        ? strings.t("error.oversized")
        : strings.t("error.unreadable");
      return;
    }
    if (!parsed.ok) {
      panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
      return;
    }
    if (!panel.activeChat || parsed.chatGuid !== panel.activeChat.guid)
      return;

    var prevCount = panel.messages.length;
    var prevLastGuid = prevCount > 0 ? panel.messages[prevCount - 1].guid : "";
    var wasNearBottom = threadFlick
      ? (threadFlick.contentY + threadFlick.height >= threadFlick.contentHeight - Style.space(60))
      : true;

    panel.errorText = "";
    panel.serverMessages = parsed.messages;
    M.cacheSet(panel.messageCache, parsed.chatGuid, parsed.messages);
    panel.updateNowMs(false);
    panel.rebuildThreadMessages();
    var newLastGuid = panel.messages.length > 0 ? panel.messages[panel.messages.length - 1].guid : "";

    // Clear local unread state on this chat immediately
    if (panel.activeChat.unread) {
      var updated = [];
      var unread = 0;
      for (var i = 0; i < panel.chats.length; i++) {
        var c = panel.chats[i];
        if (c.guid === parsed.chatGuid) {
          c = Object.assign({}, c, { unread: false });
          panel.activeChat = c;
        }
        if (c.unread)
          unread++;
        updated.push(c);
      }
      panel.chats = updated;
      panel.unreadCount = unread;
    }

    if (panel._pendingScrollBottom || (newLastGuid !== prevLastGuid && wasNearBottom)) {
      panel._stickyBottom = true;
      panel.scrollThreadToBottom();
    } else {
      panel._stickyBottom = wasNearBottom;
    }
    panel._pendingScrollBottom = false;
    panel.fetchMissingThumbs();
  }

  function fetchMissingThumbs() {
    if (!panel.opened || panel.previewState !== "" || !panel.activeChat)
      return;
    if (thumbFlushTimer.running)
      panel.flushThumbUpdates();
    var missing = M.collectMissingThumbGuids(panel.messages, panel.thumbPaths, panel.thumbFailed, 24);
    if (missing.length === 0)
      return;
    var chatGuid = String(panel.activeChat.guid || "");
    if (thumbsProcess.running && panel._thumbsChatGuid === chatGuid) {
      var hasNew = false;
      for (var i = 0; i < missing.length; i++) {
        if (!panel._thumbsInFlight[missing[i]]) {
          hasNew = true;
          break;
        }
      }
      if (!hasNew)
        return;
    }
    if (thumbsProcess.running)
      thumbsProcess.running = false;
    var nextInFlight = {};
    for (var j = 0; j < missing.length; j++)
      nextInFlight[missing[j]] = true;
    panel.thumbsGeneration++;
    thumbsProcess.nextGen = panel.thumbsGeneration;
    panel._thumbsChatGuid = chatGuid;
    panel._thumbsInFlight = nextInFlight;
    thumbsProcess.command = ["python3", panel.bridgePath, "fetch-thumbs"].concat(missing);
    thumbsProcess.running = true;
  }

  function flushThumbUpdates() {
    thumbFlushTimer.stop();
    var updates = panel._pendingThumbUpdates;
    var failed = panel._pendingThumbFailed;
    var hasUpdates = updates && Object.keys(updates).length > 0;
    var hasFailed = failed && Object.keys(failed).length > 0;
    if (hasUpdates) {
      panel._pendingThumbUpdates = ({});
      var res = M.cachePutMap(panel.thumbPaths, panel._thumbOrder, updates, M.MAX_CACHED_THUMBS);
      panel._thumbOrder = res.order;
      if (res.changed)
        panel.thumbPaths = res.map;
    }
    if (hasFailed) {
      panel._pendingThumbFailed = ({});
      var nextFailed = Object.assign({}, panel.thumbFailed, failed);
      panel.thumbFailed = nextFailed;
    }
  }

  function handleThumbLine(line) {
    var trimmed = String(line || "").trim();
    if (trimmed === "")
      return;
    var item;
    try {
      item = JSON.parse(trimmed);
    } catch (_e) {
      return;
    }
    var guid = String(item.guid || "");
    if (guid === "")
      return;
    if (item.ok && item.thumbPath) {
      var p = String(item.thumbPath);
      if (panel.thumbPaths[guid] !== p) {
        panel._pendingThumbUpdates[guid] = p;
        if (!thumbFlushTimer.running)
          thumbFlushTimer.start();
      }
    } else if (panel.thumbFailed[guid] !== true) {
      panel._pendingThumbFailed[guid] = true;
      if (!thumbFlushTimer.running)
        thumbFlushTimer.start();
    }
  }

  function scrollThreadToBottom() {
    Qt.callLater(function () {
      if (!threadFlick)
        return;
      var maxY = Math.max(0, threadFlick.contentHeight - threadFlick.height);
      threadFlick.contentY = maxY;
    });
  }

  // --- sending & attachments -----------------------------------------------

  function sendMessage() {
    if (!panel.canSend || !panel.activeChat)
      return;
    var text = String(composerField.text || "").trim();
    var fileObj = panel.stagedFile;
    var filePath = fileObj ? String(fileObj.path || "") : "";
    var replyObj = panel.replyingTo;
    var replyGuid = replyObj ? String(replyObj.guid || "") : "";
    if (text === "" && filePath === "")
      return;

    var now = Date.now();
    var localId = "pending-" + now + "-" + Math.floor(Math.random() * 10000);
    var pendingItem = {
      localId: localId,
      chatGuid: panel.activeChat.guid,
      text: text,
      filePath: filePath,
      fileName: fileObj ? String(fileObj.name || "attachment") : "",
      fileSize: fileObj ? (Number(fileObj.size) || 0) : 0,
      fileMime: fileObj ? String(fileObj.mimeType || "") : "",
      fileKind: fileObj ? M.attachmentKind(fileObj) : "file",
      isImage: fileObj ? (fileObj.isImage === true) : false,
      replyTo: replyObj,
      sentAtMs: now,
      dateMs: now,
      confirmed: false,
      serverGuids: []
    };

    // Optimistic insert: render immediately and clear the composer so sending feels instant.
    panel._activeSend = {
      localId: localId,
      chatGuid: panel.activeChat.guid,
      text: text,
      stagedFile: fileObj,
      replyTo: replyObj
    };
    panel.pendingMessages = panel.pendingMessages.concat([pendingItem]);
    composerField.text = "";
    panel.stagedFile = null;
    panel.replyingTo = null;
    panel.nowMs = now;
    panel.rebuildThreadMessages();
    panel.scrollThreadToBottom();

    panel.sending = true;
    panel.errorText = "";
    panel.noticeText = "";
    panel.sendGeneration++;
    sendProcess.nextGen = panel.sendGeneration;
    sendTimeout.restart();
    var sendArgs = [
      "python3",
      panel.bridgePath,
      "send",
      panel.activeChat.guid,
      "--text=" + text,
      "--file=" + filePath
    ];
    if (replyGuid !== "") {
      sendArgs.push("--reply-to=" + replyGuid);
    }
    sendProcess.command = sendArgs;
    sendProcess.running = true;
  }

  function removePending(localId) {
    var next = [];
    for (var i = 0; i < panel.pendingMessages.length; i++) {
      if (panel.pendingMessages[i].localId !== localId)
        next.push(panel.pendingMessages[i]);
    }
    panel.pendingMessages = next;
    panel.rebuildThreadMessages();
  }

  function confirmPending(localId, guids, dateMs) {
    var next = [];
    for (var i = 0; i < panel.pendingMessages.length; i++) {
      var item = panel.pendingMessages[i];
      if (item.localId === localId) {
        next.push(Object.assign({}, item, {
          confirmed: true,
          serverGuids: Array.isArray(guids) ? guids : [],
          dateMs: dateMs > 0 ? dateMs : item.dateMs
        }));
      } else {
        next.push(item);
      }
    }
    panel.pendingMessages = next;
    panel.rebuildThreadMessages();
  }

  function pickAttachment() {
    if (panel.filePicking || panel.sending || (!panel.activeChat && !panel.composeMode))
      return;
    panel.filePicking = true;
    panel.errorText = "";
    pickProcess.command = ["python3", panel.bridgePath, "pick-file"];
    pickProcess.running = true;
  }

  function pasteAttachment() {
    if (panel.pasting || panel.sending || (!panel.activeChat && !panel.composeMode))
      return;
    panel.pasting = true;
    panel.errorText = "";
    pasteProcess.command = ["python3", panel.bridgePath, "paste-clipboard"];
    pasteProcess.running = true;
  }

  function importContactsVcf() {
    if (panel.importingContacts || panel.filePicking || panel.sending)
      return;
    panel.importingContacts = true;
    panel.filePicking = true;
    panel.errorText = "";
    importVcfProcess.command = ["python3", panel.bridgePath, "pick-vcard", "--push-to-server"];
    importVcfProcess.running = true;
  }

  function openAttachment(att) {
    if (!att || !att.guid || panel.openingAttachment || openAttProcess.running)
      return;
    panel.openingAttachment = true;
    panel.errorText = "";
    panel.showNotice(strings.t("status.openingAttachment").arg(String(att.name || "attachment")));
    openAttTimeout.restart();
    openAttProcess.command = [
      "python3",
      panel.bridgePath,
      "open-attachment",
      att.guid,
      "--name",
      att.name || "attachment"
    ];
    openAttProcess.running = true;
  }

  function openUrl(url) {
    var target = String(url || "").trim();
    if (!M.isSafeHttpUrl(target))
      return;
    if (openUrlProcess.running)
      openUrlProcess.running = false;
    openUrlProcess.command = ["xdg-open", target];
    openUrlProcess.running = true;
  }

  function copyAuthCode(code, notifyDesktop) {
    var clean = String(code || "").trim();
    if (!/^[A-Za-z0-9]{4,10}$/.test(clean))
      return false;
    panel.copiedCode = clean;
    copiedResetTimer.restart();
    panel.errorText = "";
    panel.showNotice(strings.t("status.copiedCode").arg(clean));
    if (panel.previewState !== "")
      return true;
    if (copyCodeProcess.running)
      copyCodeProcess.running = false;
    var cmd = ["python3", panel.bridgePath, "copy-code", "--code", clean];
    if (notifyDesktop === true)
      cmd.push("--notify");
    copyCodeProcess.command = cmd;
    copyCodeProcess.running = true;
    return true;
  }

  function copyLatestAuthCode(notifyDesktop) {
    if (panel.latestAuthCode && panel.latestAuthCode.code) {
      panel.copyAuthCode(panel.latestAuthCode.code, notifyDesktop === true);
      return panel.latestAuthCode.code;
    }
    if (panel.previewState !== "")
      return "none";
    if (copyCodeProcess.running)
      copyCodeProcess.running = false;
    var cmd = ["python3", panel.bridgePath, "copy-code"];
    if (notifyDesktop === true)
      cmd.push("--notify");
    copyCodeProcess.command = cmd;
    copyCodeProcess.running = true;
    return "pending";
  }

  // --- inline contact rename (1:1 chats) -----------------------------------

  function startRename() {
    if (!panel.activeChat || panel.activeChat.isGroup || !panel.activeChat.handle)
      return;
    panel.renaming = true;
    renameField.text = panel.activeChat.subtitle !== "" ? panel.activeChat.title : "";
    Qt.callLater(function () {
      renameField.forceActiveFocus();
      renameField.selectAll();
    });
  }

  function saveAlias() {
    if (!panel.activeChat || !panel.activeChat.handle || panel.savingAlias)
      return;
    panel.savingAlias = true;
    aliasProcess.command = [
      "python3",
      panel.bridgePath,
      "set-alias",
      panel.activeChat.handle,
      String(renameField.text || "").trim()
    ];
    aliasProcess.running = true;
  }

  // --- keyboard cursor for inbox -------------------------------------------

  function moveCursor(delta) {
    if (panel.activeChat || panel.filteredChats.length === 0)
      return;
    if (!panel.cursorActive) {
      panel.cursorActive = true;
      return;
    }
    panel.cursor = Math.max(0, Math.min(panel.filteredChats.length - 1, panel.cursor + delta));
    panel.scrollInboxCursorIntoView();
  }

  function scrollInboxCursorIntoView() {
    Qt.callLater(function () {
      if (!inboxFlick || panel.cursor < 0 || panel.cursor >= chatRepeater.count)
        return;
      var row = chatRepeater.itemAt(panel.cursor);
      if (!row)
        return;
      var margin = Style.space(6);
      var top = row.mapToItem(inboxFlick.contentItem, 0, 0).y;
      var bottom = top + row.height;
      var maxY = Math.max(0, inboxFlick.contentHeight - inboxFlick.height);
      if (top < inboxFlick.contentY + margin)
        inboxFlick.contentY = Math.max(0, top - margin);
      else if (bottom > inboxFlick.contentY + inboxFlick.height - margin)
        inboxFlick.contentY = Math.min(maxY, bottom + margin - inboxFlick.height);
    });
  }

  // --- panel lifecycle -----------------------------------------------------

  onOpenedChanged: {
    if (panel.opened)
      panel.onOpen();
    else
      panel.stopThreadWork();
  }

  function onOpen() {
    panel.nowMs = Date.now();
    if (panel.composeMode) {
      Qt.callLater(function () {
        composeToField.forceActiveFocus();
      });
    } else if (panel.activeChat) {
      panel.refreshMessages(false);
      panel.fetchMissingThumbs();
      Qt.callLater(function () {
        composerField.forceActiveFocus();
      });
    } else {
      panel.cursorActive = panel.inboxSearchOpen;
      panel.cursor = 0;
      if (inboxFlick)
        inboxFlick.contentY = 0;
      panel.refreshChats(false);
      Qt.callLater(function () {
        if (panel.inboxSearchOpen)
          inboxFilterField.forceActiveFocus();
        else
          keys.forceActiveFocus();
      });
    }
  }

  onPreviewStateChanged: applyPreviewState()

  function applyPreviewState() {
    if (panel.previewState === "") {
      panel.composeMode = false;
      panel.activeChat = null;
      panel.stagedFile = null;
      panel.refreshChats(true);
      return;
    }
    panel.stopThreadWork();
    panel.chatsGeneration++;
    chatsProcess.running = false;
    panel.fetchingChats = false;
    chatsTimeout.stop();
    if (panel.previewState === "bar")
      return;
    var now = Date.now();
    var demoChats = [
      { index: 0, guid: "demo-1", title: "Home Lab", subtitle: "4 people", handle: "", isGroup: true, participantCount: 4, lastText: "Fresh desk setup before the morning coffee", lastDateMs: now - 120000, lastFromMe: false, unread: true },
      { index: 1, guid: "demo-2", title: "Mom", subtitle: "(312) 555-0142", handle: "+13125550142", isGroup: false, participantCount: 1, lastText: "Are we still on for Sunday dinner at 6?", lastDateMs: now - 900000, lastFromMe: false, unread: true },
      { index: 2, guid: "demo-3", title: "Weekend Crew", subtitle: "5 people", handle: "", isGroup: true, participantCount: 5, lastText: "Tee time moved to 8:20 AM", lastDateMs: now - 3600000, lastFromMe: true, unread: false },
      { index: 3, guid: "demo-4", title: "Bike Shop", subtitle: "(312) 555-0188", handle: "+13125550188", isGroup: false, participantCount: 1, lastText: "Wheel true is done, ready for pickup anytime", lastDateMs: now - 7200000, lastFromMe: false, unread: false },
      { index: 4, guid: "demo-5", title: "Climbing", subtitle: "3 people", handle: "", isGroup: true, participantCount: 3, lastText: "New boulders are up on the main wall", lastDateMs: now - 14400000, lastFromMe: false, unread: false },
      { index: 5, guid: "demo-6", title: "Dad", subtitle: "(312) 555-0119", handle: "+13125550119", isGroup: false, participantCount: 1, lastText: "Got the package, thanks!", lastDateMs: now - 86400000, lastFromMe: false, unread: false },
      { index: 6, guid: "demo-7", title: "Trivia Night", subtitle: "6 people", handle: "", isGroup: true, participantCount: 6, lastText: "[Image]", lastDateMs: now - 92000000, lastFromMe: false, unread: false },
      { index: 7, guid: "demo-8", title: "Studio", subtitle: "(312) 555-0174", handle: "+13125550174", isGroup: false, participantCount: 1, lastText: "Pushed the latest build to staging", lastDateMs: now - 172800000, lastFromMe: true, unread: false },
      { index: 8, guid: "demo-9", title: "Book Club", subtitle: "4 people", handle: "", isGroup: true, participantCount: 4, lastText: "Next chapter discussion is Thursday", lastDateMs: now - 259200000, lastFromMe: false, unread: false },
      { index: 9, guid: "demo-10", title: "(312) 555-0193", subtitle: "", handle: "+13125550193", isGroup: false, participantCount: 1, lastText: "Sounds good, see you then", lastDateMs: now - 345600000, lastFromMe: false, unread: false }
    ];
    panel.chats = demoChats;
    panel.contacts = [
      { handle: "+13125550142", name: "Mom", displayHandle: "(312) 555-0142" },
      { handle: "+13125550119", name: "Dad", displayHandle: "(312) 555-0119" },
      { handle: "+13125550188", name: "Bike Shop", displayHandle: "(312) 555-0188" }
    ];
    panel.unreadCount = 2;
    panel.nowMs = now;
    panel.errorText = "";
    panel.noticeText = "";

    if (panel.previewState === "inbox-2fa" || panel.previewState === "thread-2fa") {
      demoChats.unshift({
        index: 0,
        guid: "demo-2fa",
        title: "Apple",
        subtitle: "33221",
        handle: "33221",
        isGroup: false,
        participantCount: 1,
        lastText: "Your Apple Account code is: 482910. Do not share it with anyone.",
        lastDateMs: now - 45000,
        lastFromMe: false,
        unread: true
      });
      for (var di = 0; di < demoChats.length; di++)
        demoChats[di].index = di;
      panel.chats = demoChats;
      panel.unreadCount = 3;
    }

    if (panel.previewState === "thread-2fa") {
      panel.composeMode = false;
      panel.activeChat = demoChats[0];
      panel.stagedFile = null;
      panel.pendingReactions = [];
      panel.serverMessages = [
        {
          guid: "m-2fa-1",
          text: "Your Apple Account code is: 482910. Do not share it with anyone.",
          isFromMe: false,
          dateMs: now - 45000,
          dateDeliveredMs: 0,
          dateReadMs: 0,
          senderName: "Apple",
          attachments: [],
          reactions: [],
          replyTo: null
        }
      ];
      panel.rebuildThreadMessages();
      panel.open();
      panel.scrollThreadToBottom();
      return;
    }

    if (panel.previewState === "thread" || panel.previewState === "thread-react" || panel.previewState === "thread-reply") {
      panel.composeMode = false;
      panel.activeChat = demoChats[0];
      panel.stagedFile = null;
      panel.pendingReactions = [];
      var photoAtt = panel.previewPhotoPath !== ""
        ? [{ guid: "demo-att-1", name: "desk-coffee.png", mimeType: "image/png", totalBytes: 245760, isImage: true, thumbPath: panel.previewPhotoPath }]
        : [];
      panel.serverMessages = [
        {
          guid: "m1",
          text: "Finally got iMessage running natively in the Omarchy bar",
          isFromMe: true,
          dateMs: now - 1800000,
          dateDeliveredMs: now - 1798000,
          dateReadMs: now - 1700000,
          senderName: "",
          attachments: [],
          reactions: [
            { type: "like", count: 2, fromMe: false, senders: ["Noah", "Sam"], emoji: "" },
            { type: "love", count: 1, fromMe: true, senders: ["You"], emoji: "" }
          ],
          replyTo: null
        },
        {
          guid: "m2",
          text: "Wait with zero Mac mini on the desk?",
          isFromMe: false,
          dateMs: now - 1650000,
          dateDeliveredMs: 0,
          dateReadMs: 0,
          senderName: "Noah",
          attachments: [],
          reactions: [
            { type: "laugh", count: 1, fromMe: true, senders: ["You"], emoji: "" }
          ],
          replyTo: {
            guid: "m1",
            senderName: "You",
            text: "Finally got iMessage running natively in the Omarchy bar",
            isFromMe: true
          }
        },
        {
          guid: "m3",
          text: "https://github.com/8thlyr/imessage-box",
          isFromMe: true,
          dateMs: now - 1500000,
          dateDeliveredMs: now - 1498000,
          dateReadMs: now - 1450000,
          senderName: "",
          attachments: [],
          reactions: [],
          replyTo: null
        },
        {
          guid: "m4",
          text: "Fresh desk setup before the morning coffee",
          isFromMe: false,
          dateMs: now - 120000,
          dateDeliveredMs: 0,
          dateReadMs: 0,
          senderName: "Sam",
          attachments: photoAtt,
          reactions: [
            { type: "emphasize", count: 1, fromMe: false, senders: ["Noah"], emoji: "" }
          ],
          replyTo: null
        },
        {
          guid: "m5",
          text: "Cleanest desk setup yet",
          isFromMe: true,
          dateMs: now - 60000,
          dateDeliveredMs: now - 59000,
          dateReadMs: now - 45000,
          senderName: "",
          attachments: [],
          reactions: [],
          replyTo: {
            guid: "m4",
            senderName: "Sam",
            text: "Fresh desk setup before the morning coffee",
            isFromMe: false
          }
        }
      ];
      panel.reactingMessageGuid = panel.previewState === "thread-react" ? "m2" : "";
      panel.replyingTo = panel.previewState === "thread-reply"
        ? { guid: "m2", senderName: "Noah", text: "Wait with zero Mac mini on the desk?", isFromMe: false }
        : null;
      panel.rebuildThreadMessages();
      panel.open();
      panel.scrollThreadToBottom();
    } else if (panel.previewState === "compose") {
      panel.activeChat = null;
      panel.composeMode = true;
      panel.composeService = "iMessage";
      panel.composeSuggestionIndex = 0;
      composeToField.text = "Mom";
      composeMsgField.text = "See you Sunday at 6!";
      panel.stagedFile = panel.previewPhotoPath !== ""
        ? { path: panel.previewPhotoPath, name: "desk-coffee.png", size: 245760, isImage: true }
        : null;
      panel.open();
    } else if (panel.previewState === "inbox" || panel.previewState === "inbox-search" || panel.previewState === "inbox-2fa") {
      panel.composeMode = false;
      panel.activeChat = null;
      panel.stagedFile = null;
      panel.inboxSearchOpen = panel.previewState === "inbox-search";
      panel.inboxFilter = panel.previewState === "inbox-search" ? "bike" : "";
      inboxFilterField.text = panel.inboxFilter;
      panel.cursorActive = panel.inboxSearchOpen;
      panel.cursor = 0;
      panel.open();
    }
  }

  Component.onCompleted: {
    if (panel.previewState !== "")
      panel.applyPreviewState();
    else
      panel.refreshChats(true);
  }

  // --- IPC -----------------------------------------------------------------

  ShellIpc {
    target: panel.ipcTarget

    function open(): void { panel.open(); }
    function close(): void { panel.close(); }
    function show(): void { panel.open(); }
    function hide(): void { panel.close(); }
    function toggle(): void { panel.toggle(); }
    function unread(): string { return String(panel.unreadCount); }
    function openChat(chatGuid: string): string {
      panel.openChatByGuid(chatGuid);
      return "ok";
    }
    function compose(): string {
      panel.open();
      panel.startCompose();
      return "ok";
    }
    function preview(mode: string, photoPath: string): string {
      panel.previewPhotoPath = String(photoPath || "");
      panel.previewState = String(mode || "");
      return "ok";
    }
    function copyCode(): string {
      return panel.copyLatestAuthCode(true);
    }
    function refresh(): string {
      panel.refreshChats(true);
      if (panel.activeChat)
        panel.refreshMessages(false);
      return "ok";
    }
  }

  // --- timers --------------------------------------------------------------

  // Background poll every 15s (configurable) for desktop notifications & unread badge.
  Timer {
    interval: panel.pollIntervalMs
    running: panel.previewState === ""
    repeat: true
    onTriggered: panel.refreshChats(true)
  }

  // Faster thread poll (5s) only while the user is actively viewing a conversation.
  Timer {
    interval: 5 * 1000
    running: panel.previewState === "" && panel.opened && panel.activeChat !== null && !panel.sending
    repeat: true
    onTriggered: panel.refreshMessages(false)
  }

  // Follow-up sync after sending so slower group-chat chat.db writes reconcile fast.
  Timer {
    id: postSendRefreshTimer
    interval: 1500
    onTriggered: {
      if (!panel.activeChat || panel.previewState !== "")
        return;
      panel.refreshMessages(false);
      panel._postSendAttempts++;
      if (panel._postSendAttempts < 2 && (panel.pendingMessages.length > 0 || panel.pendingReactions.length > 0)) {
        interval = 2500;
        restart();
      } else {
        interval = 1500;
      }
    }
  }

  Timer {
    id: noticeTimer
    interval: 3500
    onTriggered: panel.noticeText = ""
  }

  Timer {
    id: copiedResetTimer
    interval: 2200
    onTriggered: panel.copiedCode = ""
  }

  Timer {
    id: highlightTimer
    interval: 1200
    onTriggered: panel.highlightedMessageGuid = ""
  }

  Timer {
    id: thumbFlushTimer
    interval: 32
    repeat: false
    onTriggered: panel.flushThumbUpdates()
  }

  Timer {
    id: openAttTimeout
    interval: 65 * 1000
    onTriggered: {
      if (!panel.openingAttachment)
        return;
      panel.openingAttachment = false;
      openAttProcess.running = false;
      panel.errorText = strings.t("error.timeout");
    }
  }

  Timer {
    id: chatsTimeout
    interval: 20 * 1000
    onTriggered: {
      if (!panel.fetchingChats)
        return;
      panel.fetchingChats = false;
      panel.chatsGeneration++;
      chatsProcess.running = false;
      panel.errorText = strings.t("error.timeout");
    }
  }

  Timer {
    id: messagesTimeout
    interval: 25 * 1000
    onTriggered: {
      if (!panel.fetchingMessages)
        return;
      panel.fetchingMessages = false;
      panel.messagesGeneration++;
      messagesProcess.running = false;
      panel.errorText = strings.t("error.timeout");
    }
  }

  Timer {
    id: sendTimeout
    interval: 155 * 1000
    onTriggered: {
      if (!panel.sending)
        return;
      panel.sending = false;
      panel.sendGeneration++;
      panel.newChatGeneration++;
      sendProcess.running = false;
      newChatProcess.running = false;
      var active = panel._activeSend;
      panel._activeSend = null;
      if (active) {
        panel.removePending(active.localId);
        if (panel.activeChat && panel.activeChat.guid === active.chatGuid) {
          if (String(composerField.text || "") === "" && active.text)
            composerField.text = active.text;
          if (panel.stagedFile === null && active.stagedFile)
            panel.stagedFile = active.stagedFile;
          if (panel.replyingTo === null && active.replyTo)
            panel.replyingTo = active.replyTo;
        }
      }
      panel.errorText = strings.t("error.timeout");
    }
  }

  Timer {
    id: reactTimeout
    interval: 35 * 1000
    onTriggered: {
      if (!panel.reacting)
        return;
      panel.reacting = false;
      panel.reactGeneration++;
      reactProcess.running = false;
      var active = panel._activeReact;
      panel._activeReact = null;
      if (active)
        panel.removePendingReaction(active.localId);
      panel.errorText = strings.t("error.timeout");
    }
  }

  // --- processes -----------------------------------------------------------

  Process {
    id: chatsProcess
    property int nextGen: 0
    property int activeGen: 0
    stdout: StdioCollector { id: chatsOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      chatsProcess.activeGen = chatsProcess.nextGen;
    }
    onExited: function (exitCode) {
      if (chatsProcess.activeGen !== panel.chatsGeneration)
        return;
      if (!panel.fetchingChats)
        return;
      if (chatsOut.text && chatsOut.text.trim() !== "") {
        panel.applyChatsPayload(chatsOut.text);
      } else {
        panel.fetchingChats = false;
        chatsTimeout.stop();
        panel.errorText = exitCode === 124 ? strings.t("error.timeout") : strings.t("error.network");
      }
    }
  }

  Process {
    id: messagesProcess
    property int nextGen: 0
    property string nextChatGuid: ""
    property int activeGen: 0
    property string activeChatGuid: ""
    stdout: StdioCollector { id: messagesOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      messagesProcess.activeGen = messagesProcess.nextGen;
      messagesProcess.activeChatGuid = messagesProcess.nextChatGuid;
    }
    onExited: function (exitCode) {
      if (messagesProcess.activeGen !== panel.messagesGeneration)
        return;
      if (!panel.fetchingMessages)
        return;
      if (messagesOut.text && messagesOut.text.trim() !== "") {
        panel.applyMessagesPayload(messagesOut.text, messagesProcess.activeChatGuid, messagesProcess.activeGen);
      } else {
        panel.fetchingMessages = false;
        messagesTimeout.stop();
        panel.errorText = exitCode === 124 ? strings.t("error.timeout") : strings.t("error.network");
      }
    }
  }

  Process {
    id: thumbsProcess
    property int nextGen: 0
    property int activeGen: 0
    stdout: SplitParser {
      onRead: function (line) {
        if (thumbsProcess.activeGen !== panel.thumbsGeneration)
          return;
        panel.handleThumbLine(line);
      }
    }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      thumbsProcess.activeGen = thumbsProcess.nextGen;
    }
    onExited: function () {
      if (thumbsProcess.activeGen !== panel.thumbsGeneration)
        return;
      panel.flushThumbUpdates();
      panel._thumbsInFlight = ({});
    }
  }

  Process {
    id: sendProcess
    property int nextGen: 0
    property int activeGen: 0
    stdout: StdioCollector { id: sendOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      sendProcess.activeGen = sendProcess.nextGen;
    }
    onExited: function (exitCode) {
      if (sendProcess.activeGen !== panel.sendGeneration)
        return;
      panel.sending = false;
      sendTimeout.stop();
      var active = panel._activeSend;
      panel._activeSend = null;
      var stillInChat = !active || (panel.activeChat !== null && panel.activeChat.guid === active.chatGuid);
      var ok = false;
      var errCode = "send";
      var errDetail = "";
      var guids = [];
      var dateMs = 0;
      try {
        var parsed = M.parseJson(sendOut.text);
        ok = parsed.ok === true;
        if (ok) {
          guids = Array.isArray(parsed.guids) ? parsed.guids : [];
          dateMs = Number(parsed.dateMs) || 0;
        } else {
          if (parsed.error)
            errCode = parsed.error;
          if (parsed.detail)
            errDetail = String(parsed.detail);
        }
      } catch (_e) {
        ok = false;
      }
      if (exitCode === 0 && ok) {
        if (active)
          panel.confirmPending(active.localId, guids, dateMs);
        panel.errorText = "";
        panel.chatsFetchedAt = 0;
        if (stillInChat && panel.opened && panel.previewState === "") {
          panel.refreshMessages(true);
          panel._postSendAttempts = 0;
          postSendRefreshTimer.interval = 1500;
          postSendRefreshTimer.restart();
          Qt.callLater(function () {
            composerField.forceActiveFocus();
          });
        }
      } else {
        if (active) {
          panel.removePending(active.localId);
          if (panel.activeChat && panel.activeChat.guid === active.chatGuid) {
            if (String(composerField.text || "") === "" && active.text)
              composerField.text = active.text;
            if (panel.stagedFile === null && active.stagedFile)
              panel.stagedFile = active.stagedFile;
            if (panel.replyingTo === null && active.replyTo)
              panel.replyingTo = active.replyTo;
          }
        }
        panel.errorText = errCode === "send" ? strings.t("error.send") : panel.errorMessage(errCode, errDetail);
      }
    }
  }

  Process {
    id: reactProcess
    property int nextGen: 0
    property int activeGen: 0
    stdout: StdioCollector { id: reactOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      reactProcess.activeGen = reactProcess.nextGen;
    }
    onExited: function (exitCode) {
      if (reactProcess.activeGen !== panel.reactGeneration)
        return;
      panel.reacting = false;
      reactTimeout.stop();
      var active = panel._activeReact;
      panel._activeReact = null;
      var stillInChat = !active || (panel.activeChat !== null && panel.activeChat.guid === active.chatGuid);
      var ok = false;
      var errCode = "react";
      var errDetail = "";
      try {
        var parsed = M.parseJson(reactOut.text);
        ok = parsed.ok === true;
        if (!ok) {
          if (parsed.error)
            errCode = parsed.error;
          if (parsed.detail)
            errDetail = String(parsed.detail);
        }
      } catch (_e) {
        ok = false;
      }
      if (exitCode === 0 && ok) {
        if (active)
          panel.confirmPendingReaction(active.localId);
        panel.errorText = "";
        panel.chatsFetchedAt = 0;
        if (stillInChat && panel.opened && panel.previewState === "") {
          panel.refreshMessages(false);
          panel._postSendAttempts = 0;
          postSendRefreshTimer.interval = 1500;
          postSendRefreshTimer.restart();
        }
      } else {
        if (active)
          panel.removePendingReaction(active.localId);
        panel.errorText = errCode === "react" ? strings.t("error.react") : panel.errorMessage(errCode, errDetail);
      }
    }
  }

  Process {
    id: muteProcess
    property bool prevMuted: false
    stdout: StdioCollector { id: muteOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      if (exitCode === 0)
        return;
      var code = "network";
      var detail = "";
      try {
        var parsed = M.parseJson(muteOut.text);
        if (parsed && parsed.error)
          code = parsed.error;
        if (parsed && parsed.detail)
          detail = String(parsed.detail);
      } catch (_e) {}
      panel.muted = muteProcess.prevMuted;
      panel._mutedLoaded = false;
      panel.errorText = panel.errorMessage(code, detail);
    }
  }

  Process {
    id: contactsProcess
    stdout: StdioCollector { id: contactsOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      if (exitCode !== 0)
        return;
      try {
        panel.contacts = M.parseContacts(contactsOut.text);
      } catch (_e) {}
    }
  }

  Process {
    id: newChatProcess
    property int nextGen: 0
    property int activeGen: 0
    property int composeSession: 0
    stdout: StdioCollector { id: newChatOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onStarted: function () {
      newChatProcess.activeGen = newChatProcess.nextGen;
    }
    onExited: function (exitCode) {
      if (newChatProcess.activeGen !== panel.newChatGeneration)
        return;
      panel.sending = false;
      sendTimeout.stop();
      var parsed = null;
      try {
        parsed = M.parseJson(newChatOut.text);
      } catch (_e) {
        parsed = null;
      }
      // If the user backed out of compose (or started a new compose) while the
      // send was in flight, don't yank them back into the sent thread.
      var stillComposing = panel.composeMode && panel.composeSession === newChatProcess.composeSession;
      if (exitCode === 0 && parsed && parsed.ok && parsed.chat && parsed.chat.guid) {
        panel.errorText = "";
        panel.chatsFetchedAt = 0;
        if (stillComposing) {
          composeToField.text = "";
          composeMsgField.text = "";
          panel.stagedFile = null;
          panel.composeMode = false;
          panel.refreshChats(true);
          panel.openChat(parsed.chat);
        } else {
          panel.refreshChats(true);
        }
      } else {
        var code = parsed && parsed.error ? parsed.error : "newChat";
        var detail = parsed && parsed.detail ? String(parsed.detail) : "";
        panel.errorText = panel.errorMessage(code, detail);
      }
    }
  }

  Process {
    id: importVcfProcess
    stdout: StdioCollector { id: importVcfOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      panel.importingContacts = false;
      panel.filePicking = false;
      try {
        var parsed = M.parseJson(importVcfOut.text);
        if (exitCode === 0 && parsed.ok) {
          var n = Math.max(0, Number(parsed.contactsParsed) || 0);
          panel.errorText = "";
          panel.showNotice(strings.tn("status.importedContacts", n).arg(Commons.I18n.formatNumber(n)));
          panel.refreshChats(true);
          if (!contactsProcess.running) {
            contactsProcess.command = ["python3", panel.bridgePath, "contacts"];
            contactsProcess.running = true;
          }
        } else if (!parsed.cancelled && parsed.error) {
          panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
        }
      } catch (_e) {
        if (exitCode !== 0)
          panel.errorText = strings.t("error.file");
      }
      Qt.callLater(function () {
        if (panel.opened && panel.composeMode)
          composeToField.forceActiveFocus();
      });
    }
  }

  Process {
    id: pickProcess
    stdout: StdioCollector { id: pickOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (_exitCode) {
      panel.filePicking = false;
      try {
        var parsed = M.parseJson(pickOut.text);
        if (parsed.ok && parsed.path) {
          panel.stagedFile = {
            path: String(parsed.path),
            name: String(parsed.name || "attachment"),
            size: Number(parsed.size) || 0,
            mimeType: String(parsed.mimeType || ""),
            kind: M.attachmentKind(parsed),
            isImage: parsed.isImage === true
          };
          panel.errorText = "";
        } else if (!parsed.cancelled && parsed.error) {
          panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
        }
      } catch (_e) {
        // Cancelled or empty
      }
      Qt.callLater(function () {
        if (panel.opened && panel.composeMode)
          composeMsgField.forceActiveFocus();
        else if (panel.opened && panel.activeChat)
          composerField.forceActiveFocus();
      });
    }
  }

  Process {
    id: pasteProcess
    stdout: StdioCollector { id: pasteOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (_exitCode) {
      panel.pasting = false;
      try {
        var parsed = M.parseJson(pasteOut.text);
        if (parsed.ok && parsed.path) {
          panel.stagedFile = {
            path: String(parsed.path),
            name: String(parsed.name || "clipboard.png"),
            size: Number(parsed.size) || 0,
            mimeType: String(parsed.mimeType || ""),
            kind: M.attachmentKind(parsed),
            isImage: parsed.isImage === true
          };
          panel.errorText = "";
        } else if (parsed.reason === "no-file" || parsed.reason === "no-image") {
          panel.showNotice(strings.t("status.noClipboardImage"));
        } else if (parsed.error) {
          panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
        }
      } catch (_e) {
        panel.showNotice(strings.t("status.noClipboardImage"));
      }
      Qt.callLater(function () {
        if (panel.opened && panel.composeMode)
          composeMsgField.forceActiveFocus();
        else if (panel.opened && panel.activeChat)
          composerField.forceActiveFocus();
      });
    }
  }

  Process {
    id: openAttProcess
    stdout: StdioCollector { id: openAttOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      panel.openingAttachment = false;
      openAttTimeout.stop();
      var parsed = null;
      try {
        parsed = M.parseJson(openAttOut.text);
      } catch (_e) {
        parsed = null;
      }
      if (exitCode === 0 && parsed && parsed.ok && parsed.path) {
        panel.errorText = "";
        xdgOpenProcess.command = ["xdg-open", String(parsed.path)];
        xdgOpenProcess.running = true;
      } else {
        var errCode = parsed && parsed.error ? parsed.error : "";
        var errDetail = parsed && parsed.detail ? String(parsed.detail) : "";
        panel.errorText = errCode !== "" ? panel.errorMessage(errCode, errDetail) : strings.t("error.attachment");
      }
    }
  }

  Process {
    id: xdgOpenProcess
  }

  Process {
    id: openUrlProcess
  }

  Process {
    id: copyCodeProcess
    stdout: StdioCollector { id: copyCodeOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      var parsed = null;
      try {
        parsed = M.parseJson(copyCodeOut.text);
      } catch (_e) {
        parsed = null;
      }
      if (exitCode === 0 && parsed && parsed.ok && parsed.code) {
        panel.copiedCode = String(parsed.code);
        copiedResetTimer.restart();
        panel.errorText = "";
        panel.showNotice(strings.t("status.copiedCode").arg(panel.copiedCode));
      } else if (parsed && parsed.reason === "no-code") {
        panel.showNotice(strings.t("status.noRecentCode"));
      } else if (exitCode !== 0 && parsed && parsed.error) {
        panel.errorText = panel.errorMessage(parsed.error, parsed.detail);
      }
    }
  }

  Process {
    id: aliasProcess
    stdout: StdioCollector { id: aliasOut; waitForEnd: true }
    stderr: StdioCollector { waitForEnd: true }
    onExited: function (exitCode) {
      panel.savingAlias = false;
      panel.renaming = false;
      if (exitCode === 0) {
        panel.refreshChats(true);
        panel.refreshMessages(false);
      }
      Qt.callLater(function () {
        if (panel.opened && panel.activeChat)
          composerField.forceActiveFocus();
      });
    }
  }

  // --- bar icon ------------------------------------------------------------

  BarIconButton {
    id: barButton

    anchors.fill: parent
    bar: panel.bar
    text: panel.unreadCount > 0 ? panel.unreadGlyph : panel.idleGlyph
    labelText: panel.unreadCount > 0 ? Commons.I18n.formatNumber(panel.unreadCount) : ""
    active: panel.unreadCount > 0
    tooltipText: panel.barTooltip
    onPressed: function (mouseButton) {
      if (mouseButton === Qt.RightButton)
        panel.refreshChats(true);
      else
        panel.toggle();
    }
  }

  // --- dropdown panel ------------------------------------------------------

  KeyboardPanel {
    id: popout

    anchorItem: barButton
    owner: panel
    bar: panel.bar
    open: panel.opened
    yielding: panel.filePicking
    focusTarget: panel.composeMode
      ? composeToField
      : (panel.activeChat
        ? composerField
        : (panel.inboxSearchOpen ? inboxFilterField : keys))
    contentWidth: popout.fittedContentWidth(Style.space(420))
    contentHeight: popout.fittedContentHeight(body.implicitHeight, Style.space(580))

    PanelKeyCatcher {
      id: keys

      anchors.fill: parent
      focus: true
      blocked: composerField.activeFocus
        || renameField.activeFocus
        || composeToField.activeFocus
        || composeMsgField.activeFocus
        || inboxFilterField.activeFocus
      onCloseRequested: {
        if (panel.reactingMessageGuid !== "")
          panel.reactingMessageGuid = "";
        else if (panel.replyingTo !== null)
          panel.replyingTo = null;
        else if (panel.composeMode || panel.activeChat)
          panel.backToInbox();
        else if (panel.inboxSearchOpen)
          panel.toggleInboxSearch();
        else
          panel.close();
      }
      onTabRequested: function (direction) {
        panel.switchPanel(direction);
      }
      onMoveRequested: function (dx, dy) {
        if (!panel.composeMode && !panel.activeChat && dy !== 0)
          panel.moveCursor(dy);
      }
      onActivateRequested: {
        if (!panel.composeMode && !panel.activeChat && panel.cursorActive && panel.cursor >= 0 && panel.cursor < panel.filteredChats.length)
          panel.openChat(panel.filteredChats[panel.cursor]);
      }
      onTextKey: function (text, modifiers) {
        var mods = Number(modifiers) || 0;
        var raw = String(text || "");
        var key = raw.toLowerCase();
        var ctrl = (mods & Qt.ControlModifier) !== 0;
        var alt = (mods & Qt.AltModifier) !== 0;
        if (!panel.composeMode && !panel.activeChat) {
          // "/" or Ctrl+K: focus inbox search (Ctrl+K arrives as "\u000b" on some toolkits).
          if (key === "/" || (ctrl && (key === "k" || raw === "\u000b"))) {
            panel.focusInboxSearch();
            return;
          }
          // Alt+U or Ctrl+U: jump to the next unread thread.
          if ((alt || ctrl) && (key === "u" || raw === "\u0015")) {
            panel.jumpToNextUnread();
            return;
          }
        }
        if (key === "c" && !ctrl && !alt && !panel.composeMode && !panel.activeChat) {
          if (panel.latestAuthCode && panel.latestAuthCode.code)
            panel.copyAuthCode(panel.latestAuthCode.code, false);
        } else if (key === "n" && !panel.composeMode && !panel.activeChat) {
          panel.startCompose();
        } else if (key === "r" && !ctrl && !alt) {
          if (panel.activeChat) {
            panel.thumbFailed = ({});
            panel.refreshMessages(false);
          } else if (!panel.composeMode) {
            panel.refreshChats(true);
          }
        }
      }

      Column {
        id: body

        width: parent.width
        spacing: Style.space(10)

        // ==================== INBOX VIEW ====================
        Column {
          id: inboxView

          visible: !panel.composeMode && panel.activeChat === null
          width: parent.width
          spacing: Style.space(10)

          PanelHero {
            width: parent.width
            title: strings.t("hero.title")
            meta: panel.heroMeta
            foreground: panel.foreground
            fontFamily: panel.fontFamily

            iconComponent: Component {
              Text {
                text: panel.unreadCount > 0 ? panel.unreadGlyph : panel.idleGlyph
                textFormat: Text.PlainText
                color: panel.unreadCount > 0 ? panel.accent : panel.foreground
                font.family: panel.fontFamily
                font.pixelSize: Style.font.display
              }
            }

            trailingControl: Component {
              Row {
                spacing: Style.space(4)

                PanelActionButton {
                  iconText: panel.searchGlyph
                  tooltipText: M.neutralize(panel.inboxSearchOpen ? strings.t("action.clearSearch") : strings.t("action.search"))
                  foreground: panel.inboxSearchOpen ? panel.accent : panel.foreground
                  fontFamily: panel.fontFamily
                  onClicked: panel.toggleInboxSearch()
                }

                PanelActionButton {
                  iconText: panel.composeGlyph
                  tooltipText: M.neutralize(strings.t("action.newMessage"))
                  foreground: panel.foreground
                  fontFamily: panel.fontFamily
                  onClicked: panel.startCompose()
                }

                PanelActionButton {
                  visible: panel.notificationsAllowed
                  iconText: panel.muted ? panel.bellOffGlyph : panel.bellGlyph
                  tooltipText: M.neutralize(panel.muted ? strings.t("action.unmute") : strings.t("action.mute"))
                  foreground: panel.muted ? panel.dim : panel.foreground
                  fontFamily: panel.fontFamily
                  onClicked: panel.toggleMuted()
                }

                PanelActionButton {
                  iconText: panel.refreshGlyph
                  tooltipText: M.neutralize(strings.t("action.refresh"))
                  foreground: panel.foreground
                  fontFamily: panel.fontFamily
                  enabled: !panel.fetchingChats
                  onClicked: panel.refreshChats(true)
                }
              }
            }
          }

          RowLayout {
            visible: panel.inboxSearchOpen
            width: parent.width
            spacing: Style.space(6)

            TextField {
              id: inboxFilterField

              Layout.fillWidth: true
              placeholderText: strings.t("search.placeholder")
              foreground: panel.foreground
              accent: panel.accent
              hasCursor: activeFocus
              onTextChanged: {
                panel.inboxFilter = text;
                panel.cursor = 0;
                panel.cursorActive = true;
              }
              onAccepted: {
                if (panel.filteredChats.length > 0) {
                  var idx = Math.max(0, Math.min(panel.cursor, panel.filteredChats.length - 1));
                  panel.openChat(panel.filteredChats[idx]);
                }
              }
              Keys.onDownPressed: function (event) {
                panel.moveCursor(1);
                event.accepted = true;
              }
              Keys.onUpPressed: function (event) {
                panel.moveCursor(-1);
                event.accepted = true;
              }
              Keys.onEscapePressed: function (event) {
                if (inboxFilterField.text !== "") {
                  inboxFilterField.text = "";
                } else {
                  panel.toggleInboxSearch();
                }
                event.accepted = true;
              }
            }

            PanelActionButton {
              visible: inboxFilterField.text !== ""
              iconText: panel.closeGlyph
              tooltipText: M.neutralize(strings.t("action.clearSearch"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              onClicked: {
                inboxFilterField.text = "";
                inboxFilterField.forceActiveFocus();
              }
            }
          }

          // Quick-copy banner when a recent incoming 2FA code arrived
          Rectangle {
            id: authCodeBanner

            readonly property bool hasCode: panel.latestAuthCode !== null
            readonly property string codeValue: hasCode ? String(panel.latestAuthCode.code || "") : ""
            readonly property bool isCopied: codeValue !== "" && panel.copiedCode === codeValue

            visible: hasCode
            width: parent.width
            height: visible ? authCodeBannerRow.implicitHeight + Style.space(12) : 0
            radius: Math.max(Style.space(6), Style.cornerRadius)
            color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, bannerMouse.containsMouse ? 0.22 : 0.14)
            border.width: Math.max(1, Style.normalBorderWidth)
            border.color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.55)

            MouseArea {
              id: bannerMouse

              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: panel.copyAuthCode(authCodeBanner.codeValue, false)
            }

            RowLayout {
              id: authCodeBannerRow

              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(10)
              anchors.rightMargin: Style.space(10)
              spacing: Style.space(8)

              Text {
                text: panel.keyGlyph
                textFormat: Text.PlainText
                color: panel.accent
                font.family: panel.fontFamily
                font.pixelSize: Style.font.body
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Text {
                  Layout.fillWidth: true
                  text: authCodeBanner.hasCode
                    ? strings.t("code.bannerLabel").arg(String(panel.latestAuthCode.title || ""))
                    : ""
                  textFormat: Text.PlainText
                  color: panel.dim
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }

                Text {
                  Layout.fillWidth: true
                  text: authCodeBanner.codeValue
                  textFormat: Text.PlainText
                  color: panel.foreground
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.title
                  font.bold: true
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }
              }

              Rectangle {
                implicitWidth: bannerCopyRow.implicitWidth + Style.space(14)
                implicitHeight: bannerCopyRow.implicitHeight + Style.space(8)
                radius: Math.round(implicitHeight / 2)
                color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, authCodeBanner.isCopied ? 0.34 : 0.24)

                Row {
                  id: bannerCopyRow

                  anchors.centerIn: parent
                  spacing: Style.space(5)

                  Text {
                    text: authCodeBanner.isCopied ? panel.checkGlyph : panel.copyGlyph
                    textFormat: Text.PlainText
                    color: panel.accent
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.caption
                    font.bold: true
                  }

                  Text {
                    text: authCodeBanner.isCopied ? strings.t("code.copied") : strings.t("code.copy")
                    textFormat: Text.PlainText
                    color: panel.foreground
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.caption
                    font.bold: true
                  }
                }
              }
            }

            PanelToolTip {
              visible: bannerMouse.containsMouse && authCodeBanner.codeValue !== ""
              text: M.neutralize(strings.t("action.copyCode").arg(authCodeBanner.codeValue))
              fontFamily: panel.fontFamily
            }
          }

          Text {
            width: parent.width
            visible: panel.errorText !== ""
            text: panel.errorText
            textFormat: Text.PlainText
            color: Commons.Color.urgent
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          Text {
            width: parent.width
            visible: panel.noticeText !== "" && panel.errorText === ""
            text: panel.noticeText
            textFormat: Text.PlainText
            color: panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          Text {
            width: parent.width
            visible: panel.filteredChats.length === 0
            text: panel.chats.length === 0
              ? (panel.fetchingChats ? strings.t("empty.loading") : strings.t("empty.none"))
              : strings.t("search.noMatches")
            textFormat: Text.PlainText
            color: panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.body
            wrapMode: Text.WordWrap
          }

          Flickable {
            id: inboxFlick

            visible: panel.filteredChats.length > 0
            width: parent.width
            height: Math.min(contentHeight, Style.space(486))
            contentWidth: width
            contentHeight: chatListColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            interactive: contentHeight > height
            maximumFlickVelocity: 6000
            flickDeceleration: 2500
            Controls.ScrollBar.vertical: Controls.ScrollBar {
              policy: Controls.ScrollBar.AsNeeded
            }

            WheelHandler {
              acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
              target: null
              onWheel: function (event) {
                var isMouse = event.device && event.device.type === PointerDevice.Mouse;
                var delta = isMouse
                  ? (event.angleDelta.y / 120) * Style.space(100)
                  : (event.pixelDelta.y !== 0
                    ? event.pixelDelta.y * 2.0
                    : (event.angleDelta.y / 120) * Style.space(100));
                if (delta === 0) { event.accepted = false; return; }
                var maxY = Math.max(0, inboxFlick.contentHeight - inboxFlick.height);
                inboxFlick.contentY = Math.max(0, Math.min(maxY, inboxFlick.contentY - delta));
                event.accepted = true;
              }
            }

            Column {
              id: chatListColumn

              width: inboxFlick.width
              spacing: Style.space(4)

              Repeater {
                id: chatRepeater
                model: panel.filteredChats

                ChatRow {
                  required property var modelData
                  required property int index
                  width: chatListColumn.width
                  chat: modelData
                  rowIndex: index
                }
              }
            }
          }
        }

        // ==================== COMPOSE VIEW ====================
        Column {
          id: composeView

          visible: panel.composeMode
          width: parent.width
          spacing: Style.space(10)

          RowLayout {
            width: parent.width
            spacing: Style.space(8)

            PanelActionButton {
              iconText: panel.backGlyph
              tooltipText: M.neutralize(strings.t("action.back"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              onClicked: panel.backToInbox()
            }

            Text {
              Layout.fillWidth: true
              text: strings.t("compose.title")
              textFormat: Text.PlainText
              color: panel.foreground
              font.family: panel.fontFamily
              font.pixelSize: Style.font.title
              font.bold: true
            }

            PanelActionButton {
              iconText: panel.contactsGlyph
              tooltipText: M.neutralize(strings.t("action.importContacts"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.importingContacts && !panel.filePicking && !panel.sending
              onClicked: panel.importContactsVcf()
            }

            Button {
              text: panel.composeService
              tooltipText: M.neutralize(strings.t("action.switchService"))
              foreground: panel.foreground
              accent: panel.accent
              fontFamily: panel.fontFamily
              fontSize: Style.font.caption
              bordered: true
              onClicked: panel.composeService = panel.composeService === "iMessage" ? "SMS" : "iMessage"
            }
          }

          TextField {
            id: composeToField

            width: parent.width
            placeholderText: strings.t("compose.toPlaceholder")
            foreground: panel.foreground
            accent: panel.accent
            enabled: !panel.sending
            hasCursor: activeFocus
            onTextChanged: panel.composeSuggestionIndex = 0
            onAccepted: {
              if (panel.composeSuggestions.length > 0) {
                var idx = Math.max(0, Math.min(panel.composeSuggestionIndex, panel.composeSuggestions.length - 1));
                panel.applySuggestion(panel.composeSuggestions[idx]);
              } else {
                composeMsgField.forceActiveFocus();
              }
            }
            Keys.onDownPressed: function (event) {
              if (panel.composeSuggestions.length > 0) {
                panel.composeSuggestionIndex = (panel.composeSuggestionIndex + 1) % panel.composeSuggestions.length;
                event.accepted = true;
              }
            }
            Keys.onUpPressed: function (event) {
              if (panel.composeSuggestions.length > 0) {
                panel.composeSuggestionIndex = (panel.composeSuggestionIndex - 1 + panel.composeSuggestions.length) % panel.composeSuggestions.length;
                event.accepted = true;
              }
            }
            Keys.onTabPressed: function (event) {
              if (panel.composeSuggestions.length > 0) {
                var idx = Math.max(0, Math.min(panel.composeSuggestionIndex, panel.composeSuggestions.length - 1));
                panel.applySuggestion(panel.composeSuggestions[idx]);
                event.accepted = true;
              } else {
                composeMsgField.forceActiveFocus();
                event.accepted = true;
              }
            }
            Keys.onEscapePressed: function (event) {
              panel.backToInbox();
              event.accepted = true;
            }
          }

          Text {
            visible: panel.composeSuggestions.length === 0
            width: parent.width
            text: strings.t("compose.hint")
            textFormat: Text.PlainText
            color: panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
          }

          Column {
            visible: panel.composeSuggestions.length > 0
            width: parent.width
            spacing: Style.space(4)

            Repeater {
              model: panel.composeSuggestions

              CursorSurface {
                id: sugRow

                required property var modelData
                required property int index
                width: parent.width
                foreground: panel.foreground
                hasCursor: index === panel.composeSuggestionIndex
                implicitHeight: sugContent.implicitHeight + Style.space(10)

                MouseArea {
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onEntered: panel.composeSuggestionIndex = sugRow.index
                  onClicked: panel.applySuggestion(sugRow.modelData)
                }

                RowLayout {
                  id: sugContent

                  anchors.left: parent.left
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.leftMargin: Style.space(8)
                  anchors.rightMargin: Style.space(8)
                  spacing: Style.space(8)

                  Text {
                    Layout.fillWidth: true
                    text: String(sugRow.modelData.title || "")
                    textFormat: Text.PlainText
                    color: panel.foreground
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.body
                    elide: Text.ElideRight
                  }

                  Text {
                    visible: String(sugRow.modelData.subtitle || "") !== ""
                    text: String(sugRow.modelData.subtitle || "")
                    textFormat: Text.PlainText
                    color: panel.dim
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.caption
                  }
                }
              }
            }
          }

          Text {
            width: parent.width
            visible: panel.errorText !== ""
            text: panel.errorText
            textFormat: Text.PlainText
            color: Commons.Color.urgent
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          Text {
            width: parent.width
            visible: panel.noticeText !== "" && panel.errorText === ""
            text: panel.noticeText
            textFormat: Text.PlainText
            color: panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          BorderSurface {
            visible: panel.stagedFile !== null
            width: parent.width
            implicitHeight: composeStagedRow.implicitHeight + Style.space(10)
            radius: Style.cornerRadius
            color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.06)
            borderSpec: Border.controlSpec("normal", panel.foreground, panel.accent)

            RowLayout {
              id: composeStagedRow

              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(8)
              anchors.rightMargin: Style.space(6)
              spacing: Style.space(8)

              Image {
                visible: panel.stagedFile !== null && panel.stagedFile.isImage
                Layout.preferredWidth: Style.space(36)
                Layout.preferredHeight: Style.space(36)
                source: panel.stagedFile && panel.stagedFile.isImage ? M.fileUrl(panel.stagedFile.path) : ""
                fillMode: Image.PreserveAspectCrop
                clip: true
                asynchronous: true
                sourceSize.width: 96
                sourceSize.height: 96
              }

              Text {
                visible: panel.stagedFile !== null && !panel.stagedFile.isImage
                text: panel.attachmentGlyph(panel.stagedFile)
                textFormat: Text.PlainText
                color: panel.accent
                font.family: panel.fontFamily
                font.pixelSize: Style.font.title
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Text {
                  Layout.fillWidth: true
                  text: panel.stagedFile ? String(panel.stagedFile.name || "") : ""
                  textFormat: Text.PlainText
                  color: panel.foreground
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.body
                  elide: Text.ElideMiddle
                }

                Text {
                  visible: panel.stagedFile !== null && panel.stagedFile.size > 0
                  text: panel.stagedFile ? M.formatBytes(panel.stagedFile.size) : ""
                  textFormat: Text.PlainText
                  color: panel.dim
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }

              PanelActionButton {
                iconText: panel.closeGlyph
                tooltipText: M.neutralize(strings.t("action.removeAttachment"))
                foreground: panel.foreground
                fontFamily: panel.fontFamily
                enabled: !panel.sending
                onClicked: panel.stagedFile = null
              }
            }
          }

          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            PanelActionButton {
              iconText: panel.attachGlyph
              tooltipText: M.neutralize(strings.t("action.attach"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.sending && !panel.filePicking
              onClicked: panel.pickAttachment()
            }

            PanelActionButton {
              iconText: panel.pasteGlyph
              tooltipText: M.neutralize(strings.t("action.paste"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.sending && !panel.pasting
              onClicked: panel.pasteAttachment()
            }

            TextField {
              id: composeMsgField

              Layout.fillWidth: true
              placeholderText: panel.sending ? strings.t("composer.sending") : strings.t("compose.messagePlaceholder")
              foreground: panel.foreground
              accent: panel.accent
              enabled: !panel.sending
              hasCursor: activeFocus
              onAccepted: panel.sendNewChat()
              Keys.onEscapePressed: function (event) {
                if (composeMsgField.text !== "")
                  composeMsgField.text = "";
                else
                  panel.backToInbox();
                event.accepted = true;
              }
              Keys.onPressed: function (event) {
                var ctrl = (event.modifiers & Qt.ControlModifier) !== 0;
                var shift = (event.modifiers & Qt.ShiftModifier) !== 0;
                if (ctrl && event.key === Qt.Key_V) {
                  if (shift) {
                    var before = composeMsgField.text;
                    composeMsgField.paste();
                    if (composeMsgField.text === before && !composeMsgField.canPaste)
                      panel.pasteAttachment();
                    event.accepted = true;
                  } else if (!composeMsgField.canPaste) {
                    panel.pasteAttachment();
                    event.accepted = true;
                  }
                }
              }
            }

            PanelActionButton {
              iconText: panel.sendGlyph
              tooltipText: M.neutralize(strings.t("action.send"))
              foreground: panel.canSendNew ? panel.accent : panel.dim
              hoverColor: panel.accent
              fontFamily: panel.fontFamily
              enabled: panel.canSendNew
              onClicked: panel.sendNewChat()
            }
          }
        }

        // ==================== THREAD VIEW ====================
        Column {
          id: threadView

          visible: !panel.composeMode && panel.activeChat !== null
          width: parent.width
          spacing: Style.space(10)

          // Thread header
          RowLayout {
            width: parent.width
            spacing: Style.space(8)

            PanelActionButton {
              iconText: panel.backGlyph
              tooltipText: M.neutralize(strings.t("action.back"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              onClicked: panel.backToInbox()
            }

            ColumnLayout {
              Layout.fillWidth: true
              spacing: Style.space(1)
              visible: !panel.renaming

              Text {
                Layout.fillWidth: true
                text: panel.activeChat ? String(panel.activeChat.title || "") : ""
                textFormat: Text.PlainText
                color: panel.foreground
                font.family: panel.fontFamily
                font.pixelSize: Style.font.title
                font.bold: true
                elide: Text.ElideRight
              }

              Text {
                Layout.fillWidth: true
                visible: panel.activeChat && String(panel.activeChat.subtitle || "") !== ""
                text: panel.activeChat ? String(panel.activeChat.subtitle || "") : ""
                textFormat: Text.PlainText
                color: panel.dim
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
                elide: Text.ElideRight
              }
            }

            TextField {
              id: renameField

              Layout.fillWidth: true
              visible: panel.renaming
              placeholderText: strings.t("rename.placeholder")
              foreground: panel.foreground
              accent: panel.accent
              hasCursor: activeFocus
              onAccepted: panel.saveAlias()
              Keys.onEscapePressed: function (event) {
                panel.renaming = false;
                composerField.forceActiveFocus();
                event.accepted = true;
              }
            }

            PanelActionButton {
              visible: panel.renaming
              iconText: panel.checkGlyph
              tooltipText: M.neutralize(strings.t("action.saveName"))
              foreground: panel.accent
              fontFamily: panel.fontFamily
              enabled: !panel.savingAlias
              onClicked: panel.saveAlias()
            }

            PanelActionButton {
              visible: !panel.renaming && panel.activeChat !== null && !panel.activeChat.isGroup && String(panel.activeChat.handle || "") !== ""
              iconText: panel.renameGlyph
              tooltipText: M.neutralize(strings.t("action.rename"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              onClicked: panel.startRename()
            }

            PanelActionButton {
              iconText: panel.refreshGlyph
              tooltipText: M.neutralize(strings.t("action.refresh"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.fetchingMessages
              onClicked: {
                panel.thumbFailed = ({});
                panel.refreshMessages(false);
              }
            }
          }

          Text {
            width: parent.width
            visible: panel.errorText !== ""
            text: panel.errorText
            textFormat: Text.PlainText
            color: Commons.Color.urgent
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          Text {
            width: parent.width
            visible: panel.noticeText !== "" && panel.errorText === ""
            text: panel.noticeText
            textFormat: Text.PlainText
            color: panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.WordWrap
          }

          // Messages scroll region
          Flickable {
            id: threadFlick

            width: parent.width
            height: Style.space(360)
            contentWidth: width
            contentHeight: Math.max(Style.space(40), messagesColumn.implicitHeight)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            interactive: contentHeight > height
            maximumFlickVelocity: 6000
            flickDeceleration: 2500
            onContentYChanged: {
              panel._stickyBottom = (contentY + height >= contentHeight - Style.space(48));
            }
            onContentHeightChanged: {
              if (panel._stickyBottom && contentHeight > height)
                contentY = Math.max(0, contentHeight - height);
            }
            Controls.ScrollBar.vertical: Controls.ScrollBar {
              policy: Controls.ScrollBar.AsNeeded
            }

            WheelHandler {
              acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
              target: null
              onWheel: function (event) {
                var isMouse = event.device && event.device.type === PointerDevice.Mouse;
                var delta = isMouse
                  ? (event.angleDelta.y / 120) * Style.space(130)
                  : (event.pixelDelta.y !== 0
                    ? event.pixelDelta.y * 2.2
                    : (event.angleDelta.y / 120) * Style.space(130));
                if (delta === 0) { event.accepted = false; return; }
                var maxY = Math.max(0, threadFlick.contentHeight - threadFlick.height);
                threadFlick.contentY = Math.max(0, Math.min(maxY, threadFlick.contentY - delta));
                event.accepted = true;
              }
            }

            Column {
              id: messagesColumn

              width: threadFlick.width - Style.space(6)
              topPadding: Style.space(4)
              bottomPadding: Style.space(10)
              spacing: Style.space(6)

              Text {
                width: parent.width
                visible: panel.messages.length === 0
                text: panel.fetchingMessages ? strings.t("empty.threadLoading") : strings.t("empty.threadNone")
                textFormat: Text.PlainText
                color: panel.dim
                font.family: panel.fontFamily
                font.pixelSize: Style.font.body
                horizontalAlignment: Text.AlignHCenter
                topPadding: Style.space(24)
              }

              Repeater {
                id: msgRepeater
                model: panel.messages

                MessageRow {
                  required property var modelData
                  required property int index

                  width: messagesColumn.width
                  msg: modelData
                  isLastMessage: index === panel.messages.length - 1
                  showSender: panel.activeChat !== null
                    && panel.activeChat.isGroup
                    && !modelData.isFromMe
                    && (index === 0
                      || panel.messages[index - 1].isFromMe
                      || panel.messages[index - 1].senderName !== modelData.senderName)
                  showTimestamp: index === 0
                    || M.showTimeBreak(panel.messages[index - 1].dateMs, modelData.dateMs)
                }
              }
            }
          }

          // Active inline-reply preview strip
          BorderSurface {
            visible: panel.replyingTo !== null
            width: parent.width
            implicitHeight: replyStripRow.implicitHeight + Style.space(10)
            radius: Style.cornerRadius
            color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.09)
            borderSpec: Border.controlSpec("normal", panel.foreground, panel.accent)

            RowLayout {
              id: replyStripRow

              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(8)
              anchors.rightMargin: Style.space(6)
              spacing: Style.space(8)

              Rectangle {
                Layout.preferredWidth: Style.space(2)
                Layout.fillHeight: true
                Layout.minimumHeight: Style.space(24)
                radius: 1
                color: panel.accent
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Text {
                  Layout.fillWidth: true
                  text: panel.replyingTo
                    ? strings.t("reply.prefix").arg(String(panel.replyingTo.senderName || ""))
                    : ""
                  textFormat: Text.PlainText
                  color: panel.accent
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  elide: Text.ElideRight
                }

                Text {
                  Layout.fillWidth: true
                  text: panel.replyingTo ? String(panel.replyingTo.text || "") : ""
                  textFormat: Text.PlainText
                  color: panel.dim
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }
              }

              PanelActionButton {
                iconText: panel.closeGlyph
                tooltipText: M.neutralize(strings.t("action.cancelReply"))
                foreground: panel.foreground
                fontFamily: panel.fontFamily
                enabled: !panel.sending
                onClicked: panel.replyingTo = null
              }
            }
          }

          // Staged attachment preview strip
          BorderSurface {
            visible: panel.stagedFile !== null
            width: parent.width
            implicitHeight: stagedRow.implicitHeight + Style.space(10)
            radius: Style.cornerRadius
            color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.06)
            borderSpec: Border.controlSpec("normal", panel.foreground, panel.accent)

            RowLayout {
              id: stagedRow

              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(8)
              anchors.rightMargin: Style.space(6)
              spacing: Style.space(8)

              Image {
                visible: panel.stagedFile !== null && panel.stagedFile.isImage
                Layout.preferredWidth: Style.space(36)
                Layout.preferredHeight: Style.space(36)
                source: panel.stagedFile && panel.stagedFile.isImage ? M.fileUrl(panel.stagedFile.path) : ""
                fillMode: Image.PreserveAspectCrop
                clip: true
                asynchronous: true
                sourceSize.width: 96
                sourceSize.height: 96
              }

              Text {
                visible: panel.stagedFile !== null && !panel.stagedFile.isImage
                text: panel.attachmentGlyph(panel.stagedFile)
                textFormat: Text.PlainText
                color: panel.accent
                font.family: panel.fontFamily
                font.pixelSize: Style.font.title
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Text {
                  Layout.fillWidth: true
                  text: panel.stagedFile ? String(panel.stagedFile.name || "") : ""
                  textFormat: Text.PlainText
                  color: panel.foreground
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.body
                  elide: Text.ElideMiddle
                }

                Text {
                  visible: panel.stagedFile !== null && panel.stagedFile.size > 0
                  text: panel.stagedFile ? M.formatBytes(panel.stagedFile.size) : ""
                  textFormat: Text.PlainText
                  color: panel.dim
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }

              PanelActionButton {
                iconText: panel.closeGlyph
                tooltipText: M.neutralize(strings.t("action.removeAttachment"))
                foreground: panel.foreground
                fontFamily: panel.fontFamily
                enabled: !panel.sending
                onClicked: panel.stagedFile = null
              }
            }
          }

          // Composer row
          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            PanelActionButton {
              iconText: panel.attachGlyph
              tooltipText: M.neutralize(strings.t("action.attach"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.sending && !panel.filePicking
              onClicked: panel.pickAttachment()
            }

            PanelActionButton {
              iconText: panel.pasteGlyph
              tooltipText: M.neutralize(strings.t("action.paste"))
              foreground: panel.foreground
              fontFamily: panel.fontFamily
              enabled: !panel.sending && !panel.pasting
              onClicked: panel.pasteAttachment()
            }

            TextField {
              id: composerField

              Layout.fillWidth: true
              placeholderText: panel.sending ? strings.t("composer.sending") : strings.t("composer.placeholder")
              foreground: panel.foreground
              accent: panel.accent
              enabled: !panel.sending
              hasCursor: activeFocus
              onAccepted: panel.sendMessage()
              Keys.onEscapePressed: function (event) {
                if (panel.reactingMessageGuid !== "") {
                  panel.reactingMessageGuid = "";
                } else if (panel.replyingTo !== null) {
                  panel.replyingTo = null;
                } else if (composerField.text !== "") {
                  composerField.text = "";
                } else {
                  panel.backToInbox();
                }
                event.accepted = true;
              }
              Keys.onPressed: function (event) {
                if (event.key === Qt.Key_PageUp) {
                  panel.scrollThreadBy(-Math.round(threadFlick.height * 0.75));
                  event.accepted = true;
                  return;
                }
                if (event.key === Qt.Key_PageDown) {
                  panel.scrollThreadBy(Math.round(threadFlick.height * 0.75));
                  event.accepted = true;
                  return;
                }
                var ctrl = (event.modifiers & Qt.ControlModifier) !== 0;
                var shift = (event.modifiers & Qt.ShiftModifier) !== 0;
                if (ctrl && shift && event.key === Qt.Key_C && panel.activeThreadAuthCode) {
                  panel.copyAuthCode(panel.activeThreadAuthCode.code, false);
                  event.accepted = true;
                  return;
                }
                if (ctrl && event.key === Qt.Key_V) {
                  if (shift) {
                    var before = composerField.text;
                    composerField.paste();
                    if (composerField.text === before && !composerField.canPaste)
                      panel.pasteAttachment();
                    event.accepted = true;
                  } else if (!composerField.canPaste) {
                    panel.pasteAttachment();
                    event.accepted = true;
                  }
                }
              }
            }

            PanelActionButton {
              iconText: panel.sendGlyph
              tooltipText: M.neutralize(strings.t("action.send"))
              foreground: panel.canSend ? panel.accent : panel.dim
              hoverColor: panel.accent
              fontFamily: panel.fontFamily
              enabled: panel.canSend
              onClicked: panel.sendMessage()
            }
          }
        }
      }
    }
  }

  // --- inbox conversation row ----------------------------------------------

  component ChatRow: CursorSurface {
    id: chatRow

    property var chat: ({})
    property int rowIndex: 0
    readonly property bool isUnread: chatRow.chat.unread === true
    readonly property string authCode: chatRow.chat.lastFromMe ? "" : M.extractAuthCode(chatRow.chat.lastText)
    readonly property bool authCodeCopied: authCode !== "" && panel.copiedCode === authCode
    readonly property string previewLine: {
      var raw = String(chatRow.chat.lastText || "");
      if (raw === "")
        return strings.t("preview.empty");
      return chatRow.chat.lastFromMe ? strings.t("preview.you").arg(raw) : raw;
    }

    hasCursor: panel.cursorActive && panel.cursor === chatRow.rowIndex
    foreground: panel.foreground
    implicitHeight: chatRowLayout.implicitHeight + Style.space(12)

    MouseArea {
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: {
        panel.cursorActive = true;
        panel.cursor = chatRow.rowIndex;
      }
      onClicked: panel.openChat(chatRow.chat)
    }

    RowLayout {
      id: chatRowLayout

      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(10)

      // Monogram / group avatar
      Rectangle {
        Layout.preferredWidth: Style.space(32)
        Layout.preferredHeight: Style.space(32)
        radius: width / 2
        color: chatRow.isUnread
          ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.22)
          : Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.10)
        border.width: chatRow.isUnread ? Math.max(1, Style.normalBorderWidth) : 0
        border.color: panel.accent

        Text {
          anchors.centerIn: parent
          text: chatRow.chat.isGroup ? panel.groupGlyph : M.initials(chatRow.chat.title, false)
          textFormat: Text.PlainText
          color: chatRow.isUnread ? panel.accent : panel.foreground
          font.family: panel.fontFamily
          font.pixelSize: chatRow.chat.isGroup ? Style.font.body : Style.font.caption
          font.bold: !chatRow.chat.isGroup
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(2)

        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(6)

          Text {
            Layout.fillWidth: true
            text: String(chatRow.chat.title || "")
            textFormat: Text.PlainText
            color: chatRow.isUnread ? panel.accent : panel.foreground
            font.family: panel.fontFamily
            font.pixelSize: Style.font.body
            font.bold: chatRow.isUnread
            elide: Text.ElideRight
          }

          Text {
            text: M.formatRelativeTime(chatRow.chat.lastDateMs, panel.nowMs, panel.dateLocale)
            textFormat: Text.PlainText
            color: chatRow.isUnread ? panel.accent : panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            font.bold: chatRow.isUnread
          }
        }

        RowLayout {
          Layout.fillWidth: true
          spacing: Style.space(6)

          Text {
            Layout.fillWidth: true
            text: chatRow.previewLine
            textFormat: Text.PlainText
            color: chatRow.isUnread ? panel.foreground : panel.dim
            font.family: panel.fontFamily
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
            maximumLineCount: 1
          }

          Rectangle {
            id: rowCodePill

            visible: chatRow.authCode !== ""
            implicitWidth: rowCodeContent.implicitWidth + Style.space(10)
            implicitHeight: rowCodeContent.implicitHeight + Style.space(4)
            radius: Math.round(implicitHeight / 2)
            color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, rowCodeMouse.containsMouse ? 0.32 : 0.18)
            border.width: 1
            border.color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.55)

            Row {
              id: rowCodeContent

              anchors.centerIn: parent
              spacing: Style.space(4)

              Text {
                text: chatRow.authCodeCopied ? panel.checkGlyph : panel.copyGlyph
                textFormat: Text.PlainText
                color: panel.accent
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
              }

              Text {
                text: chatRow.authCodeCopied ? strings.t("code.copied") : chatRow.authCode
                textFormat: Text.PlainText
                color: panel.foreground
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }
            }

            MouseArea {
              id: rowCodeMouse

              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: function (mouse) {
                mouse.accepted = true;
                panel.copyAuthCode(chatRow.authCode, false);
              }
            }

            PanelToolTip {
              visible: rowCodeMouse.containsMouse
              text: M.neutralize(strings.t("action.copyCode").arg(chatRow.authCode))
              fontFamily: panel.fontFamily
            }
          }
        }
      }
    }
  }

  // --- message bubble row --------------------------------------------------

  component MessageRow: Column {
    id: msgRow

    property var msg: ({})
    property bool showSender: false
    property bool showTimestamp: false
    property bool isLastMessage: false
    readonly property bool outgoing: msgRow.msg.isFromMe === true
    readonly property bool isPending: msgRow.msg.pending === true
    readonly property bool canReact: !msgRow.isPending && String(msgRow.msg.guid || "") !== ""
    readonly property bool pickerOpen: msgRow.canReact && panel.reactingMessageGuid === msgRow.msg.guid
    readonly property bool isHighlighted: panel.highlightedMessageGuid !== "" && panel.highlightedMessageGuid === msgRow.msg.guid
    readonly property string myReaction: M.userReactionType(msgRow.msg.reactions)
    readonly property bool hasReactions: Array.isArray(msgRow.msg.reactions) && msgRow.msg.reactions.length > 0
    readonly property bool hasReplyTo: msgRow.msg.replyTo !== null && msgRow.msg.replyTo !== undefined && String(msgRow.msg.replyTo.guid || "") !== ""
    readonly property string receiptStatus: msgRow.isLastMessage && msgRow.outgoing && !msgRow.isPending
      ? M.receiptText(
        msgRow.msg,
        panel.nowMs,
        panel.dateLocale,
        strings.t("receipt.read"),
        strings.t("receipt.readAt"),
        strings.t("receipt.delivered")
      )
      : ""
    readonly property var msgLinks: M.extractLinks(msgRow.msg.text)
    readonly property bool linkOnly: M.isSingleLinkMessage(msgRow.msg.text, msgRow.msgLinks)
    readonly property string msgAuthCode: M.extractAuthCode(msgRow.msg.text)
    readonly property bool msgAuthCodeCopied: msgAuthCode !== "" && panel.copiedCode === msgAuthCode
    readonly property real maxBubbleWidth: Math.round(msgRow.width * 0.78)

    spacing: Style.space(3)

    Text {
      visible: msgRow.showTimestamp && msgRow.msg.dateMs > 0
      width: parent.width
      text: M.formatTimestampHeader(msgRow.msg.dateMs, panel.nowMs, panel.dateLocale)
      textFormat: Text.PlainText
      color: panel.dim
      font.family: panel.fontFamily
      font.pixelSize: Style.font.caption
      horizontalAlignment: Text.AlignHCenter
      topPadding: Style.space(4)
      bottomPadding: Style.space(2)
    }

    Text {
      visible: msgRow.showSender && String(msgRow.msg.senderName || "") !== ""
      width: parent.width
      text: String(msgRow.msg.senderName || "")
      textFormat: Text.PlainText
      color: panel.dim
      font.family: panel.fontFamily
      font.pixelSize: Style.font.caption
      leftPadding: Style.space(6)
      elide: Text.ElideRight
    }

    // Inline Tapback picker bar
    Item {
      visible: msgRow.pickerOpen
      width: parent.width
      height: pickerBar.implicitHeight
      implicitHeight: visible ? pickerBar.implicitHeight : 0

      BorderSurface {
        id: pickerBar

        anchors.right: msgRow.outgoing ? parent.right : undefined
        anchors.left: msgRow.outgoing ? undefined : parent.left
        implicitWidth: pickerRow.implicitWidth + Style.space(10)
        implicitHeight: pickerRow.implicitHeight + Style.space(6)
        width: implicitWidth
        height: implicitHeight
        radius: Math.round(height / 2)
        color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.09)
        borderSpec: Border.controlSpec("normal", panel.foreground, panel.accent)

        Row {
          id: pickerRow

          anchors.centerIn: parent
          spacing: Style.space(2)

          Repeater {
            model: panel.tapbackTypes

            Rectangle {
              id: pickBtn

              required property string modelData
              readonly property bool isMine: msgRow.myReaction === modelData
              readonly property bool isTextMark: panel.tapbackIsTextMark(modelData)
              readonly property string actionLabel: panel.tapbackActionLabel(modelData)

              width: Style.space(28)
              height: Style.space(26)
              radius: Math.round(height / 2)
              color: isMine
                ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.28)
                : (pickMouse.containsMouse
                  ? Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.14)
                  : "transparent")
              border.width: isMine ? 1 : 0
              border.color: isMine ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.72) : "transparent"

              Text {
                anchors.centerIn: parent
                text: panel.tapbackGlyph(pickBtn.modelData, "")
                textFormat: Text.PlainText
                color: pickBtn.isMine
                  ? panel.accent
                  : (pickMouse.containsMouse ? panel.accent : panel.foreground)
                font.family: panel.fontFamily
                font.pixelSize: pickBtn.isTextMark ? Style.font.caption : Style.font.body
                font.bold: pickBtn.isTextMark || pickBtn.isMine
              }

              MouseArea {
                id: pickMouse

                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                enabled: !panel.reacting || panel.previewState !== ""
                onClicked: panel.sendReaction(msgRow.msg, pickBtn.modelData)
              }

              PanelToolTip {
                visible: pickMouse.containsMouse
                text: M.neutralize(pickBtn.isMine
                  ? strings.t("tapback.remove").arg(pickBtn.actionLabel)
                  : pickBtn.actionLabel)
                fontFamily: panel.fontFamily
              }
            }
          }
        }
      }
    }

    Item {
      id: bubbleRow

      width: parent.width
      height: bubble.height
      implicitHeight: bubble.height

      HoverHandler {
        id: rowHover
      }

      Row {
        id: msgActions

        visible: msgRow.canReact && (rowHover.hovered || msgRow.pickerOpen)
        anchors.verticalCenter: bubble.verticalCenter
        anchors.right: msgRow.outgoing ? bubble.left : undefined
        anchors.rightMargin: msgRow.outgoing ? Style.space(4) : 0
        anchors.left: msgRow.outgoing ? undefined : bubble.right
        anchors.leftMargin: msgRow.outgoing ? 0 : Style.space(4)
        spacing: Style.space(2)

        PanelActionButton {
          id: replyTrigger

          iconText: panel.replyGlyph
          tooltipText: M.neutralize(strings.t("action.reply"))
          foreground: panel.replyingTo && panel.replyingTo.guid === msgRow.msg.guid ? panel.accent : panel.dim
          hoverColor: panel.accent
          fontFamily: panel.fontFamily
          onClicked: panel.startReply(msgRow.msg)
        }

        PanelActionButton {
          id: reactTrigger

          iconText: panel.reactGlyph
          tooltipText: M.neutralize(strings.t("action.react"))
          foreground: msgRow.pickerOpen ? panel.accent : panel.dim
          hoverColor: panel.accent
          fontFamily: panel.fontFamily
          onClicked: panel.toggleReactionPicker(msgRow.msg.guid)
        }
      }

      Rectangle {
        id: bubble

        readonly property real innerMaxW: Math.max(Style.space(80), msgRow.maxBubbleWidth - Style.space(18))

        anchors.right: msgRow.outgoing ? parent.right : undefined
        anchors.left: msgRow.outgoing ? undefined : parent.left
        width: Math.min(msgRow.maxBubbleWidth, Math.max(Style.space(44), bubbleContent.implicitWidth + Style.space(18)))
        height: bubbleContent.implicitHeight + Style.space(12)
        implicitHeight: height
        radius: Math.max(Style.space(8), Style.cornerRadius)
        clip: true
        opacity: msgRow.isPending ? 0.72 : 1.0
        border.width: msgRow.isHighlighted ? Math.max(1, Style.normalBorderWidth) : 0
        border.color: msgRow.isHighlighted ? panel.accent : "transparent"
        color: msgRow.outgoing
          ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, msgRow.isHighlighted ? 0.34 : 0.22)
          : Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, msgRow.isHighlighted ? 0.18 : 0.09)
        Behavior on color {
          ColorAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic }
        }

        TapHandler {
          acceptedButtons: Qt.RightButton
          onTapped: {
            if (msgRow.canReact)
              panel.toggleReactionPicker(msgRow.msg.guid);
          }
        }

        ColumnLayout {
          id: bubbleContent

          x: Style.space(9)
          y: Style.space(6)
          spacing: Style.space(6)

          // Quoted inline-reply header
          Rectangle {
            id: quoteBlock

            visible: msgRow.hasReplyTo
            Layout.maximumWidth: bubble.innerMaxW
            Layout.preferredWidth: Math.min(bubble.innerMaxW, Math.max(Style.space(72), quoteRow.implicitWidth + Style.space(14)))
            Layout.preferredHeight: quoteRow.implicitHeight + Style.space(8)
            radius: Math.max(Style.space(4), Style.cornerRadius - 3)
            color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.07)

            RowLayout {
              id: quoteRow

              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(6)
              anchors.rightMargin: Style.space(6)
              spacing: Style.space(6)

              Rectangle {
                Layout.preferredWidth: Style.space(2)
                Layout.fillHeight: true
                Layout.minimumHeight: Style.space(22)
                radius: 1
                color: panel.accent
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                Text {
                  Layout.fillWidth: true
                  Layout.maximumWidth: Math.max(Style.space(48), bubble.innerMaxW - Style.space(24))
                  text: msgRow.hasReplyTo
                    ? (msgRow.msg.replyTo.isFromMe ? strings.t("reply.you") : String(msgRow.msg.replyTo.senderName || ""))
                    : ""
                  textFormat: Text.PlainText
                  color: panel.accent
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }

                Text {
                  Layout.fillWidth: true
                  Layout.maximumWidth: Math.max(Style.space(48), bubble.innerMaxW - Style.space(24))
                  text: msgRow.hasReplyTo ? String(msgRow.msg.replyTo.text || "") : ""
                  textFormat: Text.PlainText
                  color: panel.dim
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }
              }
            }

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                if (msgRow.hasReplyTo)
                  panel.jumpToMessage(msgRow.msg.replyTo.guid);
              }
            }
          }

          // Inline attachments
          Repeater {
            model: msgRow.msg.attachments || []

            Item {
              id: attItem

              required property var modelData
              readonly property string resolvedThumb: String(modelData.thumbPath || panel.thumbPaths[modelData.guid] || "")
              readonly property bool isImageAtt: modelData.isImage === true
              readonly property bool hasThumb: isImageAtt && resolvedThumb !== ""
              readonly property bool isLoadingImg: isImageAtt && !hasThumb && panel.thumbFailed[modelData.guid] !== true
              readonly property real maxThumbW: Math.min(bubble.innerMaxW, Style.space(220))
              readonly property real maxThumbH: Style.space(180)
              readonly property real thumbScale: thumbImg.status === Image.Ready && thumbImg.implicitWidth > 0 && thumbImg.implicitHeight > 0
                ? Math.min(maxThumbW / thumbImg.implicitWidth, maxThumbH / thumbImg.implicitHeight)
                : 0
              readonly property real thumbBoxW: thumbScale > 0
                ? Math.max(Style.space(64), Math.round(thumbImg.implicitWidth * thumbScale))
                : maxThumbW
              readonly property real thumbBoxH: thumbScale > 0
                ? Math.max(Style.space(54), Math.round(thumbImg.implicitHeight * thumbScale))
                : Style.space(110)

              implicitWidth: hasThumb
                ? thumbBoxW
                : (isLoadingImg ? Math.min(bubble.innerMaxW, Style.space(170)) : Math.min(bubble.innerMaxW, Math.max(Style.space(80), attFileCard.implicitWidth)))
              implicitHeight: hasThumb
                ? thumbBoxH
                : (isLoadingImg ? Style.space(84) : Math.max(Style.space(28), attFileCard.implicitHeight))
              Layout.preferredWidth: implicitWidth
              Layout.preferredHeight: implicitHeight
              Layout.maximumWidth: bubble.innerMaxW
              clip: true

              Rectangle {
                visible: attItem.hasThumb
                anchors.fill: parent
                radius: Math.max(Style.space(4), Style.cornerRadius - 2)
                color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.06)
                clip: true

                Image {
                  id: thumbImg

                  anchors.fill: parent
                  source: attItem.hasThumb ? M.fileUrl(attItem.resolvedThumb) : ""
                  fillMode: Image.PreserveAspectFit
                  asynchronous: true
                  cache: true
                  sourceSize.width: 440
                }

                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: panel.openAttachment(attItem.modelData)
                }
              }

              Rectangle {
                visible: attItem.isLoadingImg
                anchors.fill: parent
                radius: Math.max(Style.space(4), Style.cornerRadius - 2)
                color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.08)

                Row {
                  anchors.centerIn: parent
                  spacing: Style.space(6)

                  Text {
                    text: panel.imageGlyph
                    textFormat: Text.PlainText
                    color: panel.dim
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.body
                  }

                  Text {
                    text: strings.t("attachment.loadingImage")
                    textFormat: Text.PlainText
                    color: panel.dim
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.caption
                    anchors.verticalCenter: parent.verticalCenter
                  }
                }

                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: panel.openAttachment(attItem.modelData)
                }
              }

              Rectangle {
                id: attFileCard

                visible: !attItem.hasThumb && !attItem.isLoadingImg
                width: attItem.width
                implicitWidth: Math.min(bubble.innerMaxW, attFileRow.implicitWidth + Style.space(16))
                implicitHeight: attFileRow.implicitHeight + Style.space(10)
                height: implicitHeight
                radius: Math.max(Style.space(4), Style.cornerRadius - 2)
                color: Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.08)

                RowLayout {
                  id: attFileRow

                  anchors.left: parent.left
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.leftMargin: Style.space(8)
                  anchors.rightMargin: Style.space(8)
                  spacing: Style.space(8)

                  Text {
                    text: panel.attachmentGlyph(attItem.modelData)
                    textFormat: Text.PlainText
                    color: panel.accent
                    font.family: panel.fontFamily
                    font.pixelSize: Style.font.title
                    Layout.alignment: Qt.AlignVCenter
                  }

                  ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    Text {
                      Layout.fillWidth: true
                      Layout.maximumWidth: Math.max(Style.space(48), bubble.innerMaxW - Style.space(46))
                      text: String(attItem.modelData.name || "attachment")
                      textFormat: Text.PlainText
                      color: panel.foreground
                      font.family: panel.fontFamily
                      font.pixelSize: Style.font.body
                      elide: Text.ElideMiddle
                      maximumLineCount: 1
                    }

                    Text {
                      visible: Number(attItem.modelData.totalBytes) > 0
                      text: M.formatBytes(attItem.modelData.totalBytes)
                      textFormat: Text.PlainText
                      color: panel.dim
                      font.family: panel.fontFamily
                      font.pixelSize: Style.font.caption
                    }
                  }
                }
              }

              MouseArea {
                visible: !attItem.hasThumb && !attItem.isLoadingImg
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: panel.openAttachment(attItem.modelData)
              }
            }
          }

          Text {
            id: bodyText

            visible: String(msgRow.msg.text || "") !== ""
            Layout.maximumWidth: bubble.innerMaxW
            text: String(msgRow.msg.text || "")
            textFormat: Text.PlainText
            color: msgRow.linkOnly ? panel.accent : panel.foreground
            font.family: panel.fontFamily
            font.pixelSize: Style.font.body
            font.underline: msgRow.linkOnly
            wrapMode: Text.Wrap
            lineHeight: 1.2

            MouseArea {
              visible: msgRow.linkOnly
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                if (msgRow.msgLinks.length > 0)
                  panel.openUrl(msgRow.msgLinks[0].url);
              }
            }
          }

          // Clickable link rows when URLs appear alongside text
          Repeater {
            model: msgRow.linkOnly ? [] : msgRow.msgLinks

            Item {
              id: linkChip

              required property var modelData

              implicitWidth: Math.min(bubble.innerMaxW, Math.max(Style.space(60), linkRow.implicitWidth))
              implicitHeight: Math.max(Style.space(18), linkRow.implicitHeight)
              Layout.preferredWidth: implicitWidth
              Layout.preferredHeight: implicitHeight
              Layout.maximumWidth: bubble.innerMaxW
              clip: true

              RowLayout {
                id: linkRow

                width: linkChip.width
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(5)

                Text {
                  text: panel.linkGlyph
                  textFormat: Text.PlainText
                  color: panel.accent
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  Layout.alignment: Qt.AlignVCenter
                }

                Text {
                  Layout.fillWidth: true
                  Layout.maximumWidth: Math.max(Style.space(40), bubble.innerMaxW - Style.space(22))
                  text: String(linkChip.modelData.display || linkChip.modelData.url || "")
                  textFormat: Text.PlainText
                  color: panel.accent
                  font.family: panel.fontFamily
                  font.pixelSize: Style.font.caption
                  font.underline: true
                  elide: Text.ElideRight
                  maximumLineCount: 1
                }
              }

              MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: panel.openUrl(linkChip.modelData.url)
              }
            }
          }

          // One-click 2FA code copy pill
          Rectangle {
            id: msgCodePill

            visible: msgRow.msgAuthCode !== ""
            implicitWidth: Math.min(bubble.innerMaxW, msgCodeRow.implicitWidth + Style.space(16))
            implicitHeight: msgCodeRow.implicitHeight + Style.space(8)
            Layout.preferredWidth: implicitWidth
            Layout.preferredHeight: implicitHeight
            Layout.maximumWidth: bubble.innerMaxW
            radius: Math.round(implicitHeight / 2)
            color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, msgCodeMouse.containsMouse ? 0.34 : 0.20)
            border.width: 1
            border.color: Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.62)

            Row {
              id: msgCodeRow

              anchors.centerIn: parent
              spacing: Style.space(6)

              Text {
                text: msgRow.msgAuthCodeCopied ? panel.checkGlyph : panel.copyGlyph
                textFormat: Text.PlainText
                color: panel.accent
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }

              Text {
                text: msgRow.msgAuthCodeCopied
                  ? strings.t("code.copiedWithValue").arg(msgRow.msgAuthCode)
                  : strings.t("code.copyWithValue").arg(msgRow.msgAuthCode)
                textFormat: Text.PlainText
                color: panel.foreground
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }
            }

            MouseArea {
              id: msgCodeMouse

              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: panel.copyAuthCode(msgRow.msgAuthCode, false)
            }

            PanelToolTip {
              visible: msgCodeMouse.containsMouse
              text: M.neutralize(strings.t("action.copyCode").arg(msgRow.msgAuthCode))
              fontFamily: panel.fontFamily
            }
          }
        }
      }
    }

    Text {
      visible: msgRow.isPending || msgRow.receiptStatus !== ""
      width: parent.width
      text: msgRow.isPending ? strings.t("message.sending") : msgRow.receiptStatus
      textFormat: Text.PlainText
      color: panel.dim
      font.family: panel.fontFamily
      font.pixelSize: Style.font.caption
      horizontalAlignment: Text.AlignRight
      rightPadding: Style.space(6)
    }

    Item {
      visible: msgRow.hasReactions
      width: parent.width
      height: reactFlow.implicitHeight
      implicitHeight: visible ? reactFlow.implicitHeight : 0

      Flow {
        id: reactFlow

        width: parent.width
        layoutDirection: msgRow.outgoing ? Qt.RightToLeft : Qt.LeftToRight
        spacing: Style.space(4)

        Repeater {
          model: msgRow.msg.reactions || []

          Rectangle {
            id: reactBadge

            required property var modelData
            readonly property bool isMine: modelData.fromMe === true
            readonly property bool isTextMark: panel.tapbackIsTextMark(modelData.type)
            readonly property bool canToggle: msgRow.canReact && modelData.type !== "emoji" && (!panel.reacting || panel.previewState !== "")
            readonly property int reactCount: Math.max(1, Number(modelData.count) || 1)

            width: badgeRow.implicitWidth + Style.space(12)
            height: Style.space(22)
            radius: Math.round(height / 2)
            color: isMine
              ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, badgeMouse.containsMouse ? 0.34 : 0.24)
              : Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, badgeMouse.containsMouse ? 0.16 : 0.10)
            border.width: 1
            border.color: isMine
              ? Qt.rgba(panel.accent.r, panel.accent.g, panel.accent.b, 0.68)
              : Qt.rgba(panel.foreground.r, panel.foreground.g, panel.foreground.b, 0.18)

            Row {
              id: badgeRow

              anchors.centerIn: parent
              spacing: Style.space(4)

              Text {
                anchors.verticalCenter: parent.verticalCenter
                text: panel.tapbackGlyph(reactBadge.modelData.type, reactBadge.modelData.emoji)
                textFormat: Text.PlainText
                color: reactBadge.isMine ? panel.accent : panel.foreground
                font.family: panel.fontFamily
                font.pixelSize: reactBadge.isTextMark ? Style.font.caption : Style.font.body
                font.bold: reactBadge.isTextMark || reactBadge.isMine
              }

              Text {
                visible: reactBadge.reactCount > 1
                anchors.verticalCenter: parent.verticalCenter
                text: Commons.I18n.formatNumber(reactBadge.reactCount)
                textFormat: Text.PlainText
                color: reactBadge.isMine ? panel.accent : panel.dim
                font.family: panel.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: reactBadge.isMine
              }
            }

            MouseArea {
              id: badgeMouse

              anchors.fill: parent
              hoverEnabled: true
              cursorShape: reactBadge.canToggle ? Qt.PointingHandCursor : Qt.ArrowCursor
              onClicked: {
                if (reactBadge.canToggle)
                  panel.sendReaction(msgRow.msg, reactBadge.modelData.type);
              }
            }

            PanelToolTip {
              visible: badgeMouse.containsMouse
              text: M.neutralize(M.formatReactionTooltip(
                reactBadge.modelData,
                panel.tapbackPastLabel(reactBadge.modelData.type)
              ))
              fontFamily: panel.fontFamily
            }
          }
        }
      }
    }
  }
}
