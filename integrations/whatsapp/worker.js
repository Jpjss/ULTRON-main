importScripts("pair.js");
const enc = new TextEncoder();
const key = crypto.subtle.importKey("raw", Uint8Array.from(PAIR.match(/../g), h => parseInt(h,16)),
    "AES-GCM", false, ["encrypt","decrypt"]);
async function seal(obj) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const bytes = await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:enc.encode("chrome")},
        await key, enc.encode(JSON.stringify(obj)));
    return btoa(String.fromCharCode(...iv,...new Uint8Array(bytes)));
}
async function openPacket(packet) {
    const bytes = Uint8Array.from(atob(packet), c => c.charCodeAt(0));
    const data = await crypto.subtle.decrypt({name:"AES-GCM",iv:bytes.slice(0,12),additionalData:enc.encode("ultron")},
        await key, bytes.slice(12));
    return JSON.parse(new TextDecoder().decode(data));
}
let socket;
chrome.runtime.onMessage.addListener((request,sender,reply) => {
    if (sender.id !== chrome.runtime.id || sender.frameId !== 0 ||
        sender.origin !== "https://web.whatsapp.com" || !request.draftAction) return;
    (async () => {
        const {draft} = await chrome.storage.session.get("draft");
        if (request.draftAction === "save" && !draft) {
            await chrome.storage.session.set({draft:{id:request.id,label:request.label,value:request.value}});
            return true;
        }
        if (request.draftAction === "clear" && draft?.id === request.id) {
            await chrome.storage.session.remove("draft");
            return true;
        }
        return false;
    })().then(reply, () => reply(false));
    return true;
});
function connect() {
    if (socket && socket.readyState < 2) return;
    const ws = socket = new WebSocket("ws://127.0.0.1:48761");
    const hello = crypto.randomUUID();
    let ready = false;
    const seen = new Set();
    const heartbeat = setInterval(() => {
        if (ready && ws.readyState === 1) ws.send("ping");
    }, 15000);
    ws.onclose = () => clearInterval(heartbeat);
    ws.onopen = async () => ws.send(await seal({hello}));
    ws.onmessage = async e => {
        try {
            const job = await openPacket(e.data);
            if (!ready) {
                if (job.hello !== hello || !job.challenge) return ws.close();
                ws.send(await seal({proof:job.challenge}));
                ready = true;
                return;
            }
            if (job.session !== hello || seen.has(job.id) || job.expires < Date.now()) return;
            seen.add(job.id);
            const tabs = await chrome.tabs.query({url:"https://web.whatsapp.com/*"});
            let status = tabs.length ? "multiple" : "missing";
            if (tabs.length === 1) {
                status = "unknown";
                try {
                    const tab = tabs[0];
                    if (tab.discarded || !(await chrome.tabs.sendMessage(tab.id,{probe:true},{frameId:0}))) {
                        status = "reload";
                    } else {
                        status = await chrome.tabs.sendMessage(tab.id, job, {frameId:0});
                    }
                } catch (err) {
                    if (err.message.includes("Receiving end does not exist")) status = "reload";
                }
            }
            ws.send(await seal({id:job.id,status}));
        } catch { ws.close(); }
    };
}
chrome.alarms.onAlarm.addListener(connect);
chrome.alarms.create("reconnect",{periodInMinutes:0.5});
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
