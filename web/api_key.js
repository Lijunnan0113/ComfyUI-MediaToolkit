import { app } from "../../scripts/app.js";

const MASK_HEAD = 6;
const MASK_TAIL = 6;

function maskKey(value) {
    const text = String(value ?? "");
    if (!text) return "";
    if (text.length <= MASK_HEAD + MASK_TAIL) return "•".repeat(text.length);
    return text.slice(0, MASK_HEAD) + "•".repeat(text.length - MASK_HEAD - MASK_TAIL) + text.slice(-MASK_TAIL);
}

// 仅排队时传递地址绑定，控件值始终为遮罩。失效标记非空，避免触发环境密钥回退。
const PREFIX = "⟦mtk:1⟧";
const INVALID = PREFIX + "null";
const installed = new WeakSet();

function install(node) {
    const widget = name => node.widgets?.find(w => w.name === name);
    const address = () => String(widget("base_url")?.value ?? "").trim().replace(/\/+$/, "");
    const linked = () => node.inputs?.some(i => i.name === "base_url" && i.link != null);
    let timer, key, base, input, dialog, detachKey, detachBase;
    let raw = "", bound = "", pending = false;
    let label;

    function closeDialog() {
        if (!dialog) return;
        dialog.input.value = "";
        dialog.input.removeEventListener("paste", dialog.select);
        dialog = null;
    }

    function display() {
        if (!key) return;
        key.value = raw.includes("•") ? raw : maskKey(raw);
        key.label = pending ? "API Key（请重新填写）" : label;
    }

    function commit(value) {
        raw = String(value ?? "").trim();
        bound = raw ? address() : "";
        pending = false;
        display();
    }

    function checkDestination() {
        if (raw && (!bound || bound !== address() || linked())) {
            raw = bound = "";
            pending = true;
            closeDialog();
            if (input) input.value = "";
            display();
        }
    }

    function serialize() {
        checkDestination();
        if (!key || pending) return INVALID;
        return !raw || raw.includes("•") ? raw : PREFIX + JSON.stringify([bound, raw]);
    }

    function focus() {
        checkDestination();
        input.value = raw;
    }

    function blur() {
        checkDestination();
        if (!pending && !input.value.includes("•")) commit(input.value);
        input.value = key.value;
    }

    function edit(event) {
        if (!input || event.target !== input) return;
        event.stopImmediatePropagation();
        if (event.type === "paste") {
            const text = event.clipboardData?.getData("text/plain");
            if (!text) return;
            event.preventDefault();
            input.value = text;
        }
        const text = input.value;
        if (!text.includes("•")) commit(text);
        input.value = text;
    }

    function bindInput(next) {
        if (input === next) return;
        if (input) {
            input.removeEventListener("focus", focus);
            input.removeEventListener("blur", blur);
            input.value = "";
        }
        input = next;
        if (input) {
            input.type = "password";
            input.autocomplete = "off";
            input.value = key.value;
            input.addEventListener("focus", focus);
            input.addEventListener("blur", blur);
        }
    }

    function click({ canvas, e }) {
        checkDestination();
        closeDialog();
        const state = { pasted: false };
        const popup = canvas.prompt("API Key", key.value, value => {
            checkDestination();
            if (dialog !== state) return;
            closeDialog();
            if (value != null && (state.pasted || value !== key.value)) commit(value);
        }, e, false);
        const el = popup?.querySelector("input.value");
        if (!el) return;
        dialog = state;
        state.input = el;
        state.select = () => { state.pasted = true; el.select(); };
        el.type = "password";
        el.autocomplete = "off";
        el.addEventListener("paste", state.select);
    }

    function bindKey(field) {
        label = field.label;
        const { callback, serializeValue, onClick } = field;
        field.callback = function (value, ...args) {
            if (field !== key) return;
            if (!String(value ?? "").includes("•")) commit(value);
            return callback?.call(this, key.value, ...args);
        };
        field.serializeValue = serialize;
        field.onClick = click;
        return () => Object.assign(field, { callback, serializeValue, onClick });
    }

    function bindBase(field) {
        const original = field.callback;
        field.callback = function (...args) {
            const result = original?.apply(this, args);
            checkDestination();
            return result;
        };
        return () => { field.callback = original; };
    }

    // 控件可晚于 nodeCreated 出现，Vue 折叠后也可能仅替换输入元素。
    function refresh(configured = false) {
        if (timer == null) return;
        const next = widget("api_key");
        if (next !== key) {
            closeDialog();
            bindInput(null);
            detachKey?.();
            key = next;
            detachKey = key && bindKey(key);
            if (key && !pending && !raw) commit(key.value);
            else display();
        }
        if (!key) return;
        if (base !== widget("base_url")) {
            detachBase?.();
            base = widget("base_url");
            detachBase = base && bindBase(base);
        }
        if (configured && key.value !== maskKey(raw) && (key.value || !pending)) commit(key.value);
        checkDestination();
        const el = key.inputEl ?? key.element?.querySelector?.("input")
            ?? document.querySelector(`[data-testid="node-body-${node.id}"]`)?.querySelector?.('input[aria-label="api_key"]');
        bindInput(el?.isConnected === false ? null : el);
    }

    function attach() {
        if (timer != null) return;
        timer = setInterval(refresh, 500);
        document.addEventListener("input", edit, true);
        document.addEventListener("paste", edit, true);
        refresh();
    }

    function remove() {
        if (timer == null) return;
        clearInterval(timer);
        timer = null;
        document.removeEventListener("input", edit, true);
        document.removeEventListener("paste", edit, true);
        closeDialog();
        bindInput(null);
        detachKey?.();
        detachBase?.();
        key = base = detachKey = detachBase = null;
        raw = bound = "";
    }

    const { onAdded, onRemoved, onConfigure, onWidgetChanged } = node;
    node.onRemoved = function (...args) {
        remove();
        return onRemoved?.apply(this, args);
    };
    node.onAdded = function (...args) {
        const result = onAdded?.apply(this, args);
        attach();
        return result;
    };
    node.onConfigure = function (...args) {
        const result = onConfigure?.apply(this, args);
        refresh(true);
        return result;
    };
    node.onWidgetChanged = function (...args) {
        const result = onWidgetChanged?.apply(this, args);
        if (args[0] === "base_url") checkDestination();
        return result;
    };
    attach();
}

app.registerExtension({
    name: "MediaToolkit.ImageApiKey",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI" || installed.has(node)) return;
        installed.add(node);
        install(node);
    },
});
