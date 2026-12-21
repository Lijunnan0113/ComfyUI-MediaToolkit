import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const MASK = "••••••••";
const NODE_TYPE = "MediaToolkit_GenerateImageByAPI";
const REFILL = "⟦请重新填写 API Key⟧";
const installed = new WeakSet();
const readers = new WeakMap();
const normalize = value => typeof value === "string" ? value.trim().replace(/\/+$/, "") : null;
const slotFor = scope => "MediaToolkit.apiKey:" + JSON.stringify(scope);

// graphToPrompt 同时服务于 API 导出和排队。只给实际发送的副本补值，保留原快照。
async function queueData(data) {
    const root = app.rootGraph ?? app.graph;
    if (!data?.output || !data.workflow) return data;
    let output;
    for (const [id, entry] of Object.entries(data.output)) {
        if (entry?.class_type !== NODE_TYPE || entry.inputs?.api_key !== "") continue;
        let graph = data.workflow.id === root?.id ? root : null, node;
        for (const part of id.split(":")) {
            node = graph?.getNodeById?.(part);
            graph = node?.subgraph;
        }
        const value = await readers.get(node)?.(entry.inputs.base_url) ?? REFILL;
        if (!value) continue;
        output ??= { ...data.output };
        output[id] = { ...entry, inputs: { ...entry.inputs, api_key: value } };
    }
    return output ? { ...data, output } : data;
}

function install(node) {
    const widget = name => node.widgets?.find(w => w.name === name);
    const address = () => normalize(widget("base_url")?.value);
    const linked = () => node.inputs?.some(i => i.name === "base_url" && i.link != null);
    const destination = () => linked() ? null : address();
    let timer, key, base, input, dialog, detachKey, detachBase;
    let bound = destination(), pending = false, editing = false, filled = false;
    let draft = null, saving = Promise.resolve(), version = 0;
    let label;

    function closeDialog() {
        if (!dialog) return;
        dialog.input.value = "";
        dialog.input.removeEventListener("paste", dialog.select);
        dialog = null;
    }

    function display() {
        if (!key) return;
        const value = pending ? REFILL : filled ? MASK : "";
        if (key.value !== value) key.value = value;
        key.label = pending ? "API Key（请重新填写）" : label;
    }

    function restore(value) {
        draft = null;
        filled = value === MASK;
        pending = Boolean(value && !filled);
        display();
    }

    function scope() {
        const graph = node.graph?.rootGraph ?? app.rootGraph ?? app.graph;
        return { workflow_id: graph?.id, node_id: String(node.id), base_url: bound };
    }

    // 标签页刷新只需恢复随机引用。编辑确认时提交一次，直接排队时等待尚未完成的保存。
    function save(value = draft) {
        if (value === null) return saving;
        draft = null;
        const target = scope();
        const slot = slotFor(target);
        const current = ++version;
        saving = saving.then(async () => {
            const previous = sessionStorage.getItem(slot) ?? "";
            if (!value && !previous) return;
            // 清空或替换失败时，刷新也不能恢复本次编辑已放弃的旧引用。
            if (previous) sessionStorage.removeItem(slot);
            const response = await api.fetchApi("/mediatoolkit/api-key", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ...target, api_key: value, previous }),
            });
            if (!response.ok) throw new Error();
            if (!value) return;
            const { reference } = await response.json();
            if (!reference) throw new Error();
            sessionStorage.setItem(slot, reference);
        }).catch(() => {
            if (current === version && key) restore(REFILL);
        });
        return saving;
    }

    function commit(value) {
        const text = String(value ?? "").trim();
        if (text.includes("•") || text.startsWith("⟦") || (text && !bound)) {
            restore(REFILL);
            return;
        }
        draft = text;
        filled = Boolean(text);
        pending = false;
        display();
        if (!editing) save();
    }

    function renewBinding() {
        detachKey?.();
        detachKey = key && bindKey(key);
    }

    function checkDestination() {
        const next = destination();
        if (bound === next) return false;
        // 仍在原地址下排入清空操作，等待先前的保存完成后再解除该引用。
        if (bound && (filled || draft !== null)) save("");
        bound = next;
        const invalidate = Boolean(filled || dialog || editing);
        version++;
        draft = null;
        closeDialog();
        editing = false;
        if (input) input.value = "";
        renewBinding();
        if (invalidate) restore(REFILL);
        return true;
    }

    async function readForQueue(url) {
        checkDestination();
        await save();
        if (!key || key !== widget("api_key") || pending) return REFILL;
        if (!filled) return "";
        if (!bound || normalize(url) !== bound || checkDestination()) return REFILL;
        return sessionStorage.getItem(slotFor(scope())) || REFILL;
    }

    function focus() {
        checkDestination();
        editing = true;
        input.value = pending ? "" : key.value;
        if (filled) input.select();
    }

    function blur() {
        checkDestination();
        // 输入事件已更新草稿。排队可能已提交本次编辑，失焦时不再读回明文。
        editing = false;
        save();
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
        commit(text);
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
        // ComfyUI 的 API 导出与排队共用此回调，绝不在这里交出密钥或引用。
        field.serializeValue = () => "";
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
        if ((configured || replaced) && !pending && !filled) {
            bound = destination();
            restore(saved);
        } else {
            const changed = checkDestination();
            if (configured && !changed && !pending && saved !== MASK) restore(saved);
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
        readers.set(node, readForQueue);
        timer = setInterval(refresh, 500);
        document.addEventListener("input", edit, true);
        document.addEventListener("paste", edit, true);
        refresh();
    }

    function remove() {
        if (timer == null) return;
        readers.delete(node);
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
        draft = null;
        version++;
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
    setup() {
        const queuePrompt = api.queuePrompt;
        api.queuePrompt = async function (number, data, ...args) {
            return queuePrompt.call(this, number, await queueData(data), ...args);
        };
    },
    nodeCreated(node) {
        if (node.comfyClass !== NODE_TYPE || installed.has(node)) return;
        installed.add(node);
        install(node);
    },
});
