import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const MASK = "••••••••";
const PREFIX = "mtk-rsa1:";

function bindKeyEditor(widget, commit) {
    // Vue 画布直接编辑控件。整次粘贴替换旧值，不将剪贴板原文交给响应式表单。
    widget.options = {
        ...widget.options,
        type: "password",
        autocomplete: "off",
        onPaste(event) {
            const text = event.clipboardData?.getData("text/plain");
            if (!text) return;
            event.preventDefault();
            commit(text);
            event.target.value = widget.value;
        },
    };

    // 经典画布在点击时创建编辑框。沿用宿主确认和取消，避免把原文传给 onWidgetChanged。
    widget.onClick = ({ canvas, e }) => {
        let pasted = false;
        const dialog = canvas.prompt("API Key", widget.value, (value) => {
            if (value != null && (pasted || value !== widget.value)) commit(value);
        }, e, false);
        const input = dialog?.querySelector("input.value");
        if (!input) return;
        input.type = "password";
        input.autocomplete = "off";
        input.addEventListener("paste", () => {
            pasted = true;
            input.select();
        });
    };
}

async function encryptKey(value, endpoint, previous) {
    if (!globalThis.crypto?.subtle) {
        throw new Error("API Key 加密需要 HTTPS 或 localhost，请检查 ComfyUI 访问地址");
    }
    const bytes = new TextEncoder().encode(value);
    // RSA-3072 OAEP SHA-256 的明文上限为 384 - 2 * 32 - 2。
    if (bytes.length > 318) throw new Error("直填 API Key 超过 318 字节");
    const response = await api.fetchApi("/mediatoolkit/image/public-key", { cache: "no-store" });
    if (!response.ok) throw new Error("无法读取 API Key 加密公钥，请检查节点依赖并重启 ComfyUI");
    const publicKey = await response.text();
    // 显式重填后核对服务地址、宿主公钥和输入摘要，避免留存原文或沿用重启前的密文。
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const fingerprint = btoa(String.fromCharCode(...new Uint8Array(digest)));
    if (previous?.endpoint === endpoint && previous.publicKey === publicKey && previous.fingerprint === fingerprint) {
        return previous;
    }
    const spki = Uint8Array.from(atob(publicKey), (c) => c.charCodeAt(0));
    const key = await crypto.subtle.importKey(
        "spki", spki, { name: "RSA-OAEP", hash: "SHA-256" }, false, ["encrypt"]
    );
    const label = new TextEncoder().encode(endpoint);
    const ciphertext = await crypto.subtle.encrypt({ name: "RSA-OAEP", label }, key, bytes);
    const token = PREFIX + btoa(String.fromCharCode(...new Uint8Array(ciphertext)));
    return { token, endpoint, publicKey, fingerprint };
}

app.registerExtension({
    name: "MediaToolkit.ImageApiKey",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        const widget = node.widgets?.find((w) => w.name === "api_key");
        const base = node.widgets?.find((w) => w.name === "base_url");
        if (!widget || !base) return;

        const label = widget.label;
        const initial = widget.value;
        // 保留宿主控件的响应式状态同步，只将遮罩写回原 setter。
        let owner = widget;
        while (owner && !Object.hasOwn(owner, "value")) owner = Object.getPrototypeOf(owner);
        const originalSetter = owner && Object.getOwnPropertyDescriptor(owner, "value").set;
        let secret = "";
        let pending;
        let cached;
        function commit(input) {
            const value = String(input ?? "").trim();
            secret = value.includes("•") ? MASK : value;
            pending = undefined;
            if (!secret || secret === MASK || secret.startsWith(PREFIX)) cached = undefined;
            widget.label = secret === MASK ? "API Key（请重新填写）" : label;
            originalSetter?.call(widget, secret ? MASK : "");
        }
        bindKeyEditor(widget, commit);
        // 普通工作流读取 value，执行 prompt 才调用 serializeValue。
        Object.defineProperty(widget, "value", {
            configurable: true,
            enumerable: true,
            get: () => secret ? MASK : "",
            set(input) {
                // 宿主回写显示值不算编辑，显式粘贴遮罩则必须使旧密钥失效。
                if (input !== MASK || !secret) commit(input);
            },
        });
        widget.value = initial;
        widget.serializeValue = async () => {
            if (!secret || secret === MASK || secret.startsWith(PREFIX)) return secret;
            // 同一输入复用密文，避免随机填充使宿主缓存失效。变更地址不会重绑旧密钥。
            const endpoint = String(base.value).trim().replace(/\/+$/, "");
            const current = pending ??= encryptKey(secret, endpoint, cached);
            try {
                const encrypted = await current;
                if (pending !== current) throw new Error("API Key 已更改，请重新排队");
                cached = encrypted;
                secret = encrypted.token;
                return secret;
            } catch (error) {
                if (pending === current) pending = undefined;
                throw error;
            }
        };
    },
});
