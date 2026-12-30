(() => {
    const one = selector => document.querySelector(selector);
    const clean = s => s.normalize("NFC").replace(/\u00a0/g," ").trim();
    const plain = s => clean(s).toLowerCase().replace(/[\p{Extended_Pictographic}\p{Cf}\uFE0F\p{Emoji_Modifier}]/gu,"").trim();
    const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
    const editor = () => one('#main footer [contenteditable="true"]');
    const text = box => clean(box instanceof HTMLInputElement ? box.value : box.innerText || "");
    function searchBox() {
        const fields = [...document.querySelectorAll(
            'input[type="search"],input[type="text"],input:not([type]),[contenteditable="true"],[contenteditable="plaintext-only"]'
        )].filter(el => el.getClientRects().length && !el.closest("#main,#pane-side,[role=dialog]") &&
            !el.disabled && !el.readOnly && el.getAttribute("aria-disabled") !== "true");
        const named = fields.filter(el => {
            const label = ["aria-label","placeholder","aria-placeholder","title","data-testid"]
                .map(key => el.getAttribute(key) || "").join(" ");
            return /pesquis|buscar|procurar|search/i.test(label) || el.closest('[role=search],[data-testid*="chat-list-search"]');
        });
        const side = (named.length ? named : fields).filter(el => el.closest("#side"));
        const choices = side.length ? side : named;
        return choices.length === 1 ? choices[0] : null;
    }
    function setSearch(box,value) {
        if (box instanceof HTMLInputElement) {
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(box,value);
            box.dispatchEvent(new Event("input",{bubbles:true}));
            return;
        }
        if (text(box)) {
            box.focus({preventScroll:true});
            getSelection().selectAllChildren(box);
            if (!document.execCommand("delete") || text(box)) return;
        }
        paste(box,value);
        if (document.activeElement === box && !text(box)) {
            document.execCommand("insertText",false,value);
        }
    }
    const titleOf = el => clean(el?.title || el?.innerText || "");
    const identity = value => clean(value).replace(/[\u200B\u200E\u200F\u202A-\u202E\u2066-\u2069\uFEFF]/g,"")
        .replace(/\s+/g," ").trim().toLowerCase();
    function headerName() {
        const header = [...document.querySelectorAll("#main header")].find(h => h.getClientRects().length);
        if (!header) return "";
        // Chrome can expose the avatar or action buttons before the chat title.
        // Never search secondary lines (participant names) for a matching recipient.
        for (const selector of [
            '[data-testid="conversation-info-header-chat-title"],[data-testid="conversation-info-header-title"],[data-testid="conversation-header-title"]',
            'h1,h2,[role="heading"]',
            'span[dir="auto"],span[dir="ltr"],span[title],div[dir="auto"],bdi'
        ]) {
            for (const el of header.querySelectorAll(selector)) {
                if (!el.getClientRects().length || el.closest('[role="toolbar"],[aria-hidden="true"],[data-testid*="subtitle"],[data-testid*="avatar"]')) continue;
                if (el.closest("button") && !el.closest('[data-testid*="header-title"],[data-testid*="chat-title"]') &&
                    !/dados do (grupo|contato)|(?:group|contact) info|informações do (grupo|contato)/i.test(el.closest("button").getAttribute("aria-label") || "")) continue;
                if (el.closest("button") && /^(foto|avatar|profile photo)$/i.test(titleOf(el))) continue;
                if (el.querySelector('svg,[data-icon]') && !text(el)) continue;
                let visible = text(el);
                if (el.querySelector("img[alt]")) {
                    const copy = el.cloneNode(true);
                    for (const img of copy.querySelectorAll("img[alt]")) img.replaceWith(img.alt);
                    visible = copy.textContent;
                }
                const value = identity(visible.split("\n")[0] || el.title || "");
                if (/^(?:clique (?:aqui )?para (?:ver )?(?:os )?dados do grupo|click here for group info)$/i.test(value)) continue;
                if (value) return value;
            }
        }
        return "";
    }
    function headerMatches(label) {
        return !!identity(label) && headerName() === identity(label);
    }
    function selectConversation(name, direct=false) {
        const target = name.closest('[role="button"],[role="gridcell"],[tabindex="0"],[tabindex="-1"]');
        const node = !direct && target && one("#pane-side").contains(target) && target !== one("#pane-side") ? target : name;
        name.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
        const rect = name.getBoundingClientRect();
        const opts = {bubbles:true,cancelable:true,composed:true,view:window,button:0,
            clientX:rect.left+rect.width/2,clientY:rect.top+rect.height/2,detail:1};
        for (const type of ["pointerdown","mousedown","pointerup","mouseup","click"]) {
            if (!node.isConnected) break;
            const init = {...opts,buttons:type.endsWith("down")?1:0};
            node.dispatchEvent(type.startsWith("pointer")
                ? new PointerEvent(type,{...init,pointerType:"mouse",isPrimary:true,pointerId:1})
                : new MouseEvent(type,init));
        }
    }
    function isGroup() {
        const header = one("#main header");
        if (!header) return false;
        if (header.querySelector('[data-icon="default-group"],[data-icon="group"],[data-testid="default-group"]')) return true;
        if ([...header.querySelectorAll("[aria-label],[title]")].some(el =>
            /^(?:dados do grupo|informações do grupo|group info|ver dados do grupo)$/i.test(el.getAttribute("aria-label") || el.title))) return true;
        const ids = [...document.querySelectorAll('#main .message-in,#main .message-out')]
            .map(row => row.closest("[data-id]")?.dataset.id).filter(Boolean);
        return ids.length > 0 && ids.every(id => /^(true|false)_[\d-]+@g\.us_/.test(id));
    }
    function paste(box, value) {
        box.focus({preventScroll:true});
        const data = new DataTransfer();
        data.setData("text/plain",value);
        box.dispatchEvent(new ClipboardEvent("paste",{clipboardData:data,bubbles:true,cancelable:true}));
    }
    async function wait(fn, ms=4000) {
        const end = Date.now()+ms;
        do {
            const result = fn();
            if (result) return result;
            await sleep(200);
        } while (Date.now()<end);
    }
    const receipts = message => new Set([...document.querySelectorAll('#main .message-out,#main [data-id^="true_"]')]
        .filter(row => [...row.querySelectorAll("span.selectable-text")].some(s => text(s) === message)
            && row.querySelector('[data-icon="msg-check"],[data-icon="msg-dblcheck"]'))
        .map(row => row.closest("[data-id]")?.dataset.id).filter(Boolean));
    let busy = false, ownSearch = null;
    const rawDraft = box => box.innerText.replace(/\r\n/g,"\n");
    function sendButton(box) {
        const footer = box.closest("footer");
        if (!footer || footer !== one("#main footer")) return null;
        const candidates = new Set();
        for (const el of footer.querySelectorAll("[aria-label],[title],[data-icon],[data-testid]")) {
            if (box.contains(el)) continue;
            const labels = ["aria-label","title"].map(attr => clean(el.getAttribute(attr) || ""));
            const named = labels.some(s => /^(?:enviar(?: mensagem)?|send(?: message)?)$/i.test(s));
            const icon = ["data-icon","data-testid"].some(attr =>
                /^(?:send|send-filled|wds-ic-send-filled|compose-btn-send|send-button)$/.test(el.getAttribute(attr) || ""));
            if (!named && !icon) continue;
            const button = el.closest('button,[role="button"]');
            if (!button || !footer.contains(button) || button.contains(box) ||
                !button.getClientRects().length || button.closest('[disabled],[aria-disabled="true"],[aria-hidden="true"]') ||
                getComputedStyle(button).visibility !== "visible") continue;
            const label = clean(button.getAttribute("aria-label") || "");
            if (label && !/^(?:enviar(?: mensagem)?|send(?: message)?)$/i.test(label)) continue;
            candidates.add(button);
        }
        return candidates.size === 1 ? [...candidates][0] : null;
    }
    function replaceDraft(box, value) {
        box.focus({preventScroll:true});
        if (document.activeElement !== box || editor() !== box) return;
        const selection = getSelection();
        selection.selectAllChildren(box);
        document.execCommand("insertText",false,value);
    }
    async function withDraft(job, box, label, active) {
        const {message,expires,id} = job;
        const original = rawDraft(box);
        if (!job.submit || !id || !original.trim() ||
            box.querySelector('img,a,mention,[data-mention],[contenteditable=false],strong,b,em,i,code,s,u') ||
            one('#main footer [data-testid*="quoted"],#main footer [data-icon="x-alt"]')) return "draft";
        const same = () => editor() === box && active(label);
        const backup = draftAction => chrome.runtime.sendMessage({draftAction,id,label,value:original});
        if (!await backup("save")) return "backup";
        let clicked = false, confirmed = false, restored = false, failure = "changed";
        try {
            if (same() && rawDraft(box) === original && Date.now()<expires) {
                failure = "text";
                if (original !== message) replaceDraft(box,message);
                const send = await wait(() => same() && rawDraft(box) === message && sendButton(box),3000);
                if (same() && rawDraft(box) === message) failure = "button";
                if (!same() || Date.now()>=expires) failure = "changed";
                if (send && send === sendButton(box) && same() && rawDraft(box) === message && Date.now()<expires) {
                    const before = receipts(message);
                    clicked = true;
                    send.click();
                    confirmed = !!await wait(() => same() && !text(box) &&
                        [...receipts(message)].some(item => !before.has(item)),7000);
                }
            }
        } catch { /* Always attempt safe recovery, never a second send. */ }
        try {
            if (same()) {
                if (!text(box) || (!clicked && original !== message && rawDraft(box) === message)) replaceDraft(box,original);
                restored = !!await wait(() => same() && rawDraft(box) === original,1800);
                if (restored) await backup("clear");
            }
        } catch { /* The extension popup still holds the original. */ }
        const status = confirmed ? "sent" : clicked ? "unknown" : failure;
        return status + (restored ? "_restored" : "_recovery");
    }
    async function run(job) {
        const {message,submit,expires} = job;
        const group = /^grupo:\s/i.test(job.receiver);
        const receiver = group ? job.receiver.replace(/^grupo:\s*/i,"") : job.receiver;
        const active = label => headerMatches(label) && (!group || isGroup());
        if (busy || Date.now()>=expires) return "busy";
        if (!one("#pane-side")) return "login";
        if (!receiver) return "ready";
        const query = plain(receiver);
        if (!query) return "contact";
        busy = true;
        let clicked = false;
        try {
            const matches = () => {
                const pane = one("#pane-side");
                const rows = [...pane.querySelectorAll('[role="row"],[role="listitem"]')];
                const names = rows.length ? rows.map(row => row.querySelector('span[title],span[dir="auto"]'))
                    : [...pane.querySelectorAll("span[title]")];
                return [...new Set(names)].filter(el => el?.getClientRects().length && plain(titleOf(el)) === query);
            };
            if (!matches().length) {
                const search = await wait(searchBox,2000);
                if (!search) return "search_missing";
                if (plain(text(search)) !== query) {
                    if (text(search).replace(/[\u200B\uFEFF]/g,"") && (ownSearch?.box !== search || ownSearch.value !== text(search)))
                        return "search_busy";
                    if (Date.now()>=expires) return "busy";
                    setSearch(search,query);
                    if (!await wait(() => search.isConnected && plain(text(search)) === query,2000))
                        return "search_input";
                    ownSearch = {box:search,value:text(search)};
                }
                await sleep(800);
            }
            if (!await wait(() => matches().length)) return "not_found";
            const rows = matches();
            if (rows.length !== 1) return "ambiguous";
            const label = titleOf(rows[0]);
            if (clean(receiver).toLowerCase() !== query && label.toLowerCase() !== clean(receiver).toLowerCase()) return "contact";
            if (Date.now()>=expires) return "busy";
            const previous = headerName();
            if (!active(label)) {
                selectConversation(rows[0]);
                if (!await wait(() => headerMatches(label) || headerName() !== previous, 1800)
                    && Date.now()<expires && !headerMatches(label)) {
                    const current = matches();
                    if (current.length !== 1 || titleOf(current[0]) !== label) return "ambiguous";
                    selectConversation(current[0], true);
                }
            }
            if (!await wait(() => active(label),4000)) {
                if (headerMatches(label)) return "group_unverified";
                if (!one("#main header")) return "chat_closed";
                if (previous && headerName() === previous) {
                    const selected = matches().some(el => el.closest('[aria-selected="true"],[aria-current="true"]'));
                    return selected ? "selected_mismatch" : "unchanged";
                }
                return headerName() ? "header" : "title_missing";
            }
            if (!message) return group ? "group_ready" : "ready";
            const box = await wait(() => active(label) && editor(),2000);
            if (!box) return "editor";
            if (text(box)) return await withDraft(job,box,label,active);
            if (Date.now()>=expires || !active(label)) return "busy";
            if (!text(box)) paste(box,message);
            if (!await wait(() => text(box)===message,2500)) return "text";
            if (!submit) return "drafted";
            const send = await wait(() => sendButton(box),3000);
            if (!send) return "button";
            const before = receipts(message);
            if (send!==sendButton(box) || editor()!==box || !active(label) || text(box)!==message || Date.now()>=expires) return "changed";
            clicked = true;
            send.click();
            return await wait(() => active(label) && !text(box) &&
                [...receipts(message)].some(id => !before.has(id)),7000) ? "sent" : "unknown";
        } catch { return clicked ? "unknown" : "compose"; }
        finally { busy = false; }
    }
    // A watch is bound to the open conversation, its WhatsApp ID and this page.
    // Never search or navigate when monitoring.
    let watch = null;
    function snapshot(spec) {
        const title = headerName();
        if (!title) return {error:"no_header"};
        const requested = identity(spec.name);
        // Allow decorative emoji suffixes only when the user omitted them.
        const base = value => value.replace(/[\p{Extended_Pictographic}\p{Emoji_Modifier}\u200D\uFE0F\s]+$/gu,"");
        if (title !== requested) {
            if (!requested || base(requested)!==requested || base(title)!==requested)
                return {error:"wrong_title"};
            if (spec.action==="start") {
                const names = document.querySelectorAll('#pane-side span[title]');
                if ([...names].some(el => {
                    const other = identity(el.title);
                    return el.getClientRects().length && other!==title && base(other)===requested;
                })) return {error:"ambiguous_title"};
            }
        }
        if (spec.action!=="start" && watch && watch.title!==title) return {error:"wrong_title"};
        const selector = '[data-id^="true_"],[data-id^="false_"]';
        const bubbles = ".message-in,.message-out";
        const main = document.querySelector("#main");
        if (!main) return {error:"no_header"};
        // Some layouts expose only the serialized message key on the outer row.
        const rows = [...main.querySelectorAll(bubbles + "," + selector)].filter(row => {
            if (row.closest('header,footer,[aria-hidden="true"],[data-testid*="quoted"],[role="dialog"]')) return false;
            if (row.parentElement.closest(bubbles + "," + selector)) return false;
            return row.getClientRects().length || row.querySelector('span,img,video,div')?.getClientRects().length;
        });
        if (!rows.length) return {error:main.querySelector('[data-pre-plain-text],span.selectable-text,[data-testid="msg-container"]') ? "no_id" : "no_history"};
        const items = rows.map(row => {
            const nested = row.querySelectorAll(selector);
            const id = (row.closest(selector) || (nested.length===1 && nested[0]))?.dataset?.id || "";
            const match = /^(?:true|false)_([0-9]+(?:-[0-9]+)?(?::[0-9]+)?@(g\.us|c\.us|lid|s\.whatsapp\.net|hosted\.lid|hosted))_.+/.exec(id);
            return {row,id,chat:match?.[1],group:match?.[2]==="g.us",out:id.startsWith("true_") || row.matches(".message-out") || !!row.querySelector(".message-out")};
        });
        const last = items.at(-1);
        if (!last.chat) return {error:"no_id"};
        if (last.group !== spec.group) return {error:"wrong_type"};
        if (items.some(i=>i.chat && i.chat!==last.chat)) return {error:"mixed_ids"};
        // Older system notices may have no message ID. Never skip a gap after the cursor.
        return {items:items.slice(items.findLastIndex(i=>!i.chat)+1),last,title};
    }
    // No verified chat key: only signal DOM activity. Never read or reply to text.
    function activityAnchor() {
        const main = one("#main");
        const header = main?.querySelector("header");
        const title = headerName();
        if (!header || !title) return null;
        const rows = [...main.querySelectorAll('[data-pre-plain-text],[data-testid="msg-container"],.message-in,.message-out,span.selectable-text')]
            .filter(el => !el.closest('header,footer,[aria-hidden="true"],[data-testid*="quoted"],[role="dialog"]') && el.getClientRects().length);
        return rows.length ? {header,title,rows} : null;
    }
    function readItem(item) {
        const copy = item.row.matches("[data-pre-plain-text]") ? item.row : item.row.querySelector("[data-pre-plain-text]");
        const sender = (copy?.getAttribute("data-pre-plain-text") || "").replace(/[\u200E\u200F\u202A-\u202E\u2066-\u2069]/g,"").trim().replace(/^\[[^\]]*\]\s*/,"").replace(/:\s*$/,"");
        const root = copy || item.row;
        const spans = root.matches("span.selectable-text") ? [root] :
            [...root.querySelectorAll("span.selectable-text")].filter(el =>
                !el.closest('[data-testid*="quoted"]') && !el.parentElement.closest("span.selectable-text"));
        let value = spans.length===1 ? text(spans[0]) : "";
        if (spans.length===1 && spans[0].querySelector("img[alt]")) {
            const clone=spans[0].cloneNode(true);
            for (const img of clone.querySelectorAll("img[alt]")) img.replaceWith(img.alt);
            for (const br of clone.querySelectorAll("br")) br.replaceWith("\n");
            value=clean(clone.textContent);
        }
        return {sender:sender.slice(0,80),text:value && value.length<=500 ? value : "",
            simple:!!value && value.length<=500 && !item.row.querySelector('[data-testid*="quoted"],[data-icon*="forward"],video,audio')};
    }
    // A DOM-bound session never follows a remounted chat or sends automatically.
    function boundRows(session) {
        const view = activityAnchor();
        if (!view || view.title!==session.title || view.header!==session.header ||
            editor()!==session.box || !session.cursor.isConnected) return null;
        return view.rows.filter(el => !el.parentElement.closest(
            '[data-pre-plain-text],[data-testid="msg-container"],.message-in,.message-out,span.selectable-text'));
    }
    function incoming(row, session) {
        if (row.matches(".message-out") || row.querySelector('.message-out,[data-icon*="msg-check"],[data-icon*="msg-dblcheck"]')) return {error:"occupied"};
        const item=readItem({row});
        const author=identity(item.sender);
        if (!item.text) return {error:"missing_text"};
        if (author ? author!==session.title && author!==session.name :
            !row.matches(".message-in") && !row.querySelector(".message-in")) return {error:"missing_author"};
        return item;
    }
    async function boundCommand(job, session) {
        const spec=job.watch, box=session.box;
        if (session.key!==spec.key || spec.group || spec.auto) return "different";
        const rows=boundRows(session);
        if (!rows) return "different";
        if (text(box)) return "occupied";
        const index=rows.indexOf(session.cursor);
        if (index<0) return "gap";
        if (spec.action==="poll") {
            const fresh=rows.slice(index+1);
            if (!fresh.length) return "idle";
            if (fresh.length>5) return "gap";
            const items=fresh.map(row=>incoming(row,session));
            if (items.some(item=>item.error==="occupied")) return "occupied";
            const bad=items.findIndex(item=>item.error);
            if (bad>=0) {
                session.ticket=null;
                session.latest=null;
                // Give WhatsApp one more poll to populate a newly mounted bubble.
                if (session.retry!==fresh[bad]) {
                    session.retry=fresh[bad];
                    return "validating";
                }
                session.retry=null;
                session.cursor=fresh[bad];
                return {skipped:items[bad].error,items:items.slice(0,bad),ticket:null};
            }
            session.retry=null;
            session.cursor=fresh.at(-1);
            session.latest=JSON.stringify(items.at(-1));
            session.ticket=crypto.randomUUID();
            return {ticket:session.ticket,items};
        }
        if (spec.action!=="reply" || !spec.reply?.startsWith("ULTRON: ") ||
            !session.ticket || spec.ticket!==session.ticket) return "changed";
        session.ticket=null;
        const valid=()=>watch===session && Date.now()<job.expires &&
            boundRows(session)?.at(-1)===session.cursor &&
            JSON.stringify(incoming(session.cursor,session))===session.latest &&
            !one('#main footer [data-testid*="quoted"],#main footer [data-icon="x-alt"]');
        if (!valid()) return "changed";
        busy=true;
        try {
            paste(box,spec.reply);
            const send=await wait(()=>valid() && rawDraft(box)===spec.reply && sendButton(box),1700);
            if (!send || !valid() || send!==sendButton(box) || rawDraft(box)!==spec.reply) return "changed";
            send.click();
            const receipt=await wait(()=>{
                const after=boundRows(session);
                if (watch!==session || !after || text(box) || after.at(-2)!==session.cursor) return;
                const row=after.at(-1);
                if (readItem({row}).text===spec.reply && row.querySelector('[data-icon="msg-check"],[data-icon="msg-dblcheck"]')) return row;
            },6500);
            if (!receipt) return "unknown";
            session.cursor=receipt;
            return "sent";
        } finally {busy=false;}
    }
    // Sidebar monitoring never selects a chat. Only an approved reply may navigate.
    let inbox = null;
    function sidebar(name) {
        const matches = [];
        for (const row of document.querySelectorAll('#pane-side [role="row"],#pane-side [role="listitem"]')) {
            const label=row.querySelector('span[title],span[dir="auto"]');
            if (!label?.getClientRects().length) continue;
            const title=identity(titleOf(label));
            if (title!==identity(name) && (!plain(name) || plain(name)!==identity(name) || plain(title)!==plain(name))) continue;
            matches.push({row,label,title});
        }
        return matches.length===1 ? matches[0] : {error:matches.length?"ambiguous":"absent"};
    }
    function preview(entry) {
        const {row,label}=entry;
        const badge=row.querySelector('[aria-label*="não lida" i],[aria-label*="não lid" i],[aria-label*="unread" i],[data-testid="icon-unread-count"],[data-testid="unread-count"]');
        const unread=badge ? (badge.getAttribute("aria-label") || text(badge) || "1") : "";
        const candidates=[...row.querySelectorAll('span[title],span[dir="ltr"],span[dir="auto"]')]
            .filter(el=>el!==label && !el.contains(label) && !label.contains(el) && !badge?.contains(el) &&
                !el.contains(badge) && el.getClientRects().length && !el.closest('[aria-hidden="true"]'));
        const field=candidates.find(el=>el.title) || candidates[0];
        const value=field ? clean(titleOf(field)) : "";
        const outgoing=row.querySelector('[data-icon*="msg-check"],[data-icon*="msg-dblcheck"],[data-icon*="msg-time"]');
        const body=outgoing || !value || value.length>500 || /^(rascunho|draft)\s*:/i.test(value) ? "" : value;
        return {unread,body,stamp:JSON.stringify([unread,body])};
    }
    function scanInbox(names) {
        const result=[];
        for (const name of names) {
            const entry=sidebar(name);
            const old=inbox.contacts.get(name);
            if (entry.error || (old?.title && entry.title!==old.title)) {
                if (old) old.ticket=null;
                else inbox.contacts.set(name,{ticket:null});
                result.push({name,state:entry.error==="absent"?"absent":"ambiguous"});
                continue;
            }
            const now=preview(entry);
            const next={...now,title:entry.title,ticket:old?.ticket};
            if (old?.stamp!==now.stamp) next.ticket=null;
            if (old && old.stamp!==now.stamp && now.unread && now.body) {
                next.ticket=crypto.randomUUID();
                result.push({name,state:"new",body:now.body,ticket:next.ticket});
            } else if (old?.title && !now.unread && now.body && old.body!==now.body &&
                       !/^(?:digitando|gravando|typing|recording|online)(?:…|\.{3})?$/i.test(now.body) &&
                       !/^\d{1,2}:\d\d$/.test(now.body)) {
                result.push({name,state:"activity"});
            } else result.push({name,state:now.unread && !now.body?"hidden":"ready",ticket:next.ticket});
            inbox.contacts.set(name,next);
        }
        return {contacts:result};
    }
    async function inboxCommand(job) {
        const spec=job.watch;
        if (spec.action==="inbox_start") {
            if (!one("#pane-side")) return "missing";
            inbox={key:spec.key,contacts:new Map()};
        }
        const active=inbox;
        if (!active || active.key!==spec.key) return "different";
        if (spec.action==="inbox_stop") { inbox=null; return "stopped"; }
        if (busy || Date.now()>=job.expires) return "busy";
        if (["inbox_start","inbox_poll"].includes(spec.action)) {
            for (const name of active.contacts.keys()) if (!spec.names.includes(name)) active.contacts.delete(name);
            return scanInbox(spec.names);
        }
        const old=active.contacts.get(spec.name);
        if (spec.action!=="inbox_reply" || !old?.ticket || old.ticket!==spec.ticket ||
            !spec.reply?.startsWith("ULTRON: ")) return "changed";
        const target=sidebar(spec.name);
        if (target.title!==old.title) return "target_missing";
        if (preview(target).stamp!==old.stamp) return "changed";
        const previous=headerName();
        const switching=previous!==old.title;
        if (switching && (document.hasFocus() || (editor() && text(editor())) ||
            (previous && sidebar(previous).title!==previous))) return "occupied";
        old.ticket=null;
        busy=true;
        let clicked=false;
        try {
            if (switching) {
                selectConversation(target.label);
                if (!await wait(()=>headerName()===old.title || headerName()!==previous,1800)
                        && headerName()===previous && !document.hasFocus() && inbox===active) {
                    const again=sidebar(spec.name);
                    if (again.title!==old.title || preview(again).stamp!==old.stamp) return "changed";
                    selectConversation(again.label,true);
                }
            }
            const last=()=>activityAnchor()?.rows.filter(el=>!el.parentElement.closest(
                '[data-pre-plain-text],[data-testid="msg-container"],.message-in,.message-out,span.selectable-text')).at(-1);
            const comparable=value=>clean(value).replace(/[\u200E\u200F\u2066-\u2069]/g,"").replace(/\s+/g," ");
            function problem(row) {
                if (inbox!==active || Date.now()>=job.expires) return "expired";
                if (headerName()!==old.title || isGroup()) return "header";
                if (!row) return "no_history";
                const msg=incoming(row,{title:old.title,name:identity(spec.name)});
                if (msg.error) return msg.error;
                if (comparable(msg.text)!==comparable(old.body)) return "mismatch";
                if (!editor()) return "editor";
                if (one('#main footer [data-testid*="quoted"],#main footer [data-icon="x-alt"]')) return "quoted";
                return "";
            }
            const row=await wait(()=>{const el=last(); return !problem(el) && el;},5000);
            if (!row) return problem(last()) || "changed";
            const box=editor();
            if (text(box)) return "draft";
            if (switching && document.hasFocus()) return "focused";
            paste(box,spec.reply);
            const send=await wait(()=>rawDraft(box)===spec.reply && sendButton(box),3000);
            if (switching && document.hasFocus()) return "focused";
            if (last()!==row || editor()!==box) return "remounted";
            const issue=problem(row);
            if (issue) return issue;
            if (rawDraft(box)!==spec.reply) return "text";
            if (!send || send!==sendButton(box)) return "button";
            clicked=true;
            send.click();
            return await wait(()=>{
                const el=last();
                return headerName()===old.title && !text(box) && el && el!==row &&
                    readItem({row:el}).text===spec.reply && el.querySelector('[data-icon="msg-check"],[data-icon="msg-dblcheck"]');
            },5500) ? "sent":"unknown";
        } catch { return clicked?"unknown":"compose"; }
        finally {
            busy=false;
            if (switching && previous && !document.hasFocus() && headerName()===old.title && editor() && !text(editor())) {
                const back=sidebar(previous);
                if (back.title===previous) selectConversation(back.label);
            }
        }
    }
    async function observe(job) {
        const spec = job.watch;
        if (spec.action.startsWith("inbox_")) return inboxCommand(job);
        if (spec.action==="stop") {
            if (watch?.key===spec.key) watch=null;
            return "stopped";
        }
        if (busy || Date.now()>=job.expires) return "busy";
        if (spec.action!=="start" && watch?.bound) return boundCommand(job,watch);
        if (spec.action!=="start" && watch?.anchor) {
            if (watch.key!==spec.key || spec.action!=="poll") return "different";
            const current = activityAnchor();
            const prev = watch.anchor;
            if (!current || current.header!==prev.header || current.title!==prev.title) return "different";
            if (!editor() || text(editor())) return "occupied";
            const cursor = current.rows.indexOf(prev.rows.at(-1));
            if (cursor<0) return "gap";
            if (cursor===current.rows.length-1) return "idle";
            watch.anchor=current;
            return "activity";
        }
        let state = snapshot(spec);
        if (spec.action==="start") {
            const deadline = Math.min(job.expires, Date.now()+2800);
            while ((state.error || !editor()) && Date.now()<deadline) {
                await sleep(200);
                if (busy || Date.now()>=job.expires) return "busy";
                state = snapshot(spec);
            }
        }
        if (state.error==="no_id" && spec.action==="start" && !spec.group && !spec.auto) {
            const anchor = activityAnchor();
            if (!anchor) return "no_id";
            if (!editor() || text(editor())) return "occupied";
            if (spec.supervised && !isGroup()) {
                const session={bound:true,key:spec.key,header:anchor.header,title:anchor.title,
                    name:identity(spec.name),box:editor(),cursor:anchor.rows.at(-1)};
                const rows=boundRows(session);
                if (rows?.length) {
                    session.cursor=rows.at(-1);
                    watch=session;
                    return "supervised";
                }
            }
            watch = {key:spec.key,anchor};
            return "activity_only";
        }
        if (state.error) return state.error;
        const {last,items} = state;
        if (spec.action==="start") {
            if (!editor() || text(editor())) return "occupied";
            watch={key:spec.key,chat:last.chat,title:state.title,cursor:last.id,latest:null};
            return "started";
        }
        const current = watch;
        if (!current || current.key!==spec.key || current.chat!==last.chat) return "different";
        const box = editor();
        if (!box || text(box)) return "occupied";
        if (spec.action==="poll") {
            const index = items.findIndex(i=>i.id===current.cursor);
            if (index<0) return "gap";
            const fresh=items.slice(index+1);
            if (!fresh.length) return "idle";
            if (fresh.some(i=>i.out)) return "occupied";
            if (fresh.length>5) return "gap";
            current.cursor=last.id;
            current.latest=readItem(last);
            current.ticket=crypto.randomUUID();
            return {ticket:current.ticket,items:fresh.map(readItem)};
        }
        if (spec.action!=="reply" || !spec.reply?.startsWith("ULTRON: ") ||
            !current.ticket || spec.ticket!==current.ticket || last.out || last.id!==current.cursor) return "changed";
        current.ticket=null;
        const check = () => {
            const now=snapshot(spec)?.last;
            return watch===current && now?.id===last.id && editor()===box &&
                JSON.stringify(readItem(now))===JSON.stringify(current.latest) && Date.now()<job.expires;
        };
        if (!check() || one('#main footer [data-testid*="quoted"],#main footer [data-icon="x-alt"]')) return "changed";
        busy=true;
        try {
            paste(box,spec.reply);
            const send=await wait(()=> check() && rawDraft(box)===spec.reply && sendButton(box),1700);
            if (!send || !check() || send!==sendButton(box) || rawDraft(box)!==spec.reply) return "changed";
            const before=receipts(spec.reply);
            send.click();
            const receipt=await wait(()=>{
                const now=snapshot(spec)?.last;
                if (now?.out && !text(box) && receipts(spec.reply).has(now.id) && !before.has(now.id)) return now.id;
            },6500);
            if (!receipt) return "unknown";
            current.cursor=receipt;
            return "sent";
        } finally {busy=false;}
    }
    chrome.runtime.onMessage.addListener((job,sender,reply) => {
        if (sender.id !== chrome.runtime.id || location.origin !== "https://web.whatsapp.com") return;
        if (job.probe) { reply(true); return; }
        (job.watch ? observe(job) : run(job)).then(reply, () => reply("unknown"));
        return true;
    });
})();
