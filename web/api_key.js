import { app } from "../../scripts/app.js";

const MASK_HEAD = 6;
const MASK_TAIL = 6;

function maskKey(value) {
    const text = String(value ?? "");
    if (!text) return "";
    if (text.length <= MASK_HEAD + MASK_TAIL) return "•".repeat(text.length);
    return text.slice(0, MASK_HEAD) + "•".repeat(text.length - MASK_HEAD - MASK_TAIL) + text.slice(-MASK_TAIL);
}

// 仅排队时传递地址绑定。失效标记非空，避免触发环境密钥回退。
const PREFIX = "⟦mtk:1⟧";
const INVALID = PREFIX + "null";
// 工作流仅保存非凭据标记，旧空值和用户主动清空仍使用空字符串。
const REFILL = "⟦请重新填写 API Key⟧";
const installed = new WeakSet();

function install(node) {
    const widget = name => node.widgets?.find(w => w.name === name);
    const address = () => String(widget("base_url")?.value ?? "").trim().replace(/\/+$/, "");
    const linked = () => node.inputs?.some(i => i.name === "base_url" && i.link != null);
    const destination = () => linked() ? null : address();
    let timer, key, base, input, dialog, detachKey, detachBase;
    let raw = "", bound = destination(), pending = false, editing = false;
    let label;

    function closeDialog() {
        if (!dialog) return;
        dialog.input.value = "";
        dialog.input.removeEventListener("paste", dialog.select);
        dialog = null;
    }

    function display() {
        if (!key) return;
        const mask = raw.includes("•") ? raw : maskKey(raw);
        const value = pending ? REFILL : mask;
        if (key.value !== value) key.value = value;
        key.label = pending ? "API Key（请重新填写）" : label;
    }

    function commit(value) {
        const text = String(value ?? "").trim();
        pending = text === REFILL || text === INVALID || Boolean(text && !bound);
        raw = pending ? "" : text;
        display();
    }

    function renewBinding() {
        detachKey?.();
        detachKey = key && bindKey(key);
    }

    function checkDestination() {
        const next = destination();
        if (bound === next) return false;
        bound = next;
        const invalidate = Boolean(raw || dialog || editing);
        closeDialog();
        editing = false;
        if (input) input.value = "";
        renewBinding();
        if (invalidate) commit(REFILL);
        return true;
    }

    function serialize() {
        checkDestination();
        if (!key || pending) return INVALID;
        return !raw || raw.includes("•") ? raw : PREFIX + JSON.stringify([bound, raw]);
    }

    function focus() {
        checkDestination();
        editing = true;
        input.value = raw;
    }

    function blur() {
        checkDestination();
        if (editing && !pending && !input.value.includes("•")) commit(input.value);
        editing = false;
        input.value = pending ? "" : key.value;
    }

    function edit(event) {
        if (!input || event.target !== input) return;
        event.stopImmediatePropagation();
        if (event.type === "paste") event.preventDefault();
        if (checkDestination() || (!editing && pending)) {
            input.value = "";
            return;
        }
        const text = event.type === "paste" ? event.clipboardData?.getData("text/plain") : input.value;
        if (text == null || (event.type === "paste" && !text)) return;
        if (!text.includes("•")) commit(text);
        input.value = pending ? "" : text;
    }

    function bindInput(next) {
        if (input === next) return;
        if (input) {
            input.removeEventListener("focus", focus);
            input.removeEventListener("blur", blur);
            input.value = "";
        }
        editing = false;
        input = next;
        if (input) {
            input.type = "password";
            input.autocomplete = "off";
            input.value = pending ? "" : key.value;
            input.addEventListener("focus", focus);
            input.addEventListener("blur", blur);
        }
    }

    function click({ canvas, e }) {
        checkDestination();
        closeDialog();
        const state = { pasted: false, field: key };
        const popup = canvas.prompt("API Key", key.value, value => {
            if (dialog !== state) return;
            if (checkDestination() || state.field !== widget("api_key")) {
                closeDialog();
                return;
            }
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
        // 同一个控件对象可能被撤销删除后复用。每次挂载或切换地址只接受本轮回调。
        let live = true;
        const current = () => live && field === widget("api_key");
        const { callback, serializeValue, onClick } = field;
        field.callback = function (value, ...args) {
            if (!current() || checkDestination()) {
                // 宿主可能已先回写明文。仍在使用的控件须还原当前遮罩或待重填标记。
                if (field === key) display();
                return;
            }
            if (!String(value ?? "").includes("•")) commit(value);
            return callback?.call(this, field.value, ...args);
        };
        field.serializeValue = () => current() ? serialize() : INVALID;
        field.onClick = event => {
            if (current()) click(event);
        };
        return () => {
            live = false;
            Object.assign(field, { callback, serializeValue, onClick });
        };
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
        const replaced = next !== key;
        const saved = next?.value;
        if (replaced || configured) {
            if (dialog || editing) checkDestination();
            closeDialog();
            bindInput(null);
            if (replaced) {
                if (key) key.label = label;
                key = next;
                label = key?.label;
            }
            renewBinding();
        }
        if (!key) return;
        if (base !== widget("base_url")) {
            detachBase?.();
            base = widget("base_url");
            detachBase = base && bindBase(base);
        }
        if ((configured || replaced) && !pending && !raw) {
            // 初次加载时宿主可以先设置遮罩，再设置地址。
            bound = destination();
            commit(saved);
        } else {
            const changed = checkDestination();
            if (configured && !changed && !pending && saved !== maskKey(raw)) commit(saved);
            else if (replaced || configured) display();
        }
        const el = key.inputEl ?? key.element?.querySelector?.("input")
            ?? document.querySelector(`[data-testid="node-body-${node.id}"]`)?.querySelector?.('input[aria-label="api_key"]');
        const nextInput = el?.isConnected === false ? null : el;
        if (input && input !== nextInput) {
            closeDialog();
            renewBinding();
        }
        bindInput(nextInput);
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
        if (key) key.label = label;
        key = base = detachKey = detachBase = null;
        raw = "";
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
