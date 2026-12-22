chrome.storage.session.get("draft").then(({draft}) => {
    if (!draft) return;
    document.querySelector("#info").textContent = "Cópia temporária de " + draft.label +
        ". Se precisar, copie antes de fechar o Chrome.";
    const area = document.querySelector("textarea");
    area.value = draft.value;
    area.hidden = false;
    const button = document.querySelector("button");
    button.hidden = false;
    button.onclick = async () => {
        const current = await chrome.storage.session.get("draft");
        if (current.draft?.id === draft.id) await chrome.storage.session.remove("draft");
        window.close();
    };
});
