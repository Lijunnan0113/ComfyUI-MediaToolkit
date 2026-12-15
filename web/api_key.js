import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const MASK = "••••••••";
const PREFIX = "mtk-rsa1:";

async function encryptKey(value, endpoint) {
    if (!globalThis.crypto?.subtle) {
        throw new Error("API Key 加密需要 HTTPS 或 localhost，请检查 ComfyUI 访问地址");
    }
    const bytes = new TextEncoder().encode(value);
    // RSA-3072 OAEP SHA-256 的明文上限为 384 - 2 * 32 - 2。
    if (bytes.length > 318) throw new Error("直填 API Key 超过 318 字节");
    const response = await api.fetchApi("/mediatoolkit/image/public-key", { cache: "no-store" });
    if (!response.ok) throw new Error("无法读取 API Key 加密公钥，请检查节点依赖并重启 ComfyUI");
    const spki = Uint8Array.from(atob(await response.text()), (c) => c.charCodeAt(0));
    const key = await crypto.subtle.importKey(
        "spki", spki, { name: "RSA-OAEP", hash: "SHA-256" }, false, ["encrypt"]
    );
    const label = new TextEncoder().encode(endpoint);
    const ciphertext = await crypto.subtle.encrypt({ name: "RSA-OAEP", label }, key, bytes);
    return PREFIX + btoa(String.fromCharCode(...new Uint8Array(ciphertext)));
}

app.registerExtension({
    name: "MediaToolkit.ImageApiKey",
    nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;
        const widget = node.widgets?.find((w) => w.name === "api_key");
        const base = node.widgets?.find((w) => w.name === "base_url");
        if (!widget || !base) return;

        if (widget.inputEl) {
            widget.inputEl.type = "password";
            widget.inputEl.autocomplete = "off";
        }
        const initial = widget.value;
        // 保留宿主控件的响应式状态同步，只将遮罩写回原 setter。
        let owner = widget;
        while (owner && !Object.hasOwn(owner, "value")) owner = Object.getPrototypeOf(owner);
        const originalSetter = owner && Object.getOwnPropertyDescriptor(owner, "value").set;
        let secret = "";
        let pending;
        // 普通工作流读取 value，执行 prompt 才调用 serializeValue。
        Object.defineProperty(widget, "value", {
            configurable: true,
            enumerable: true,
            get: () => secret ? MASK : "",
            set(input) {
                const value = String(input ?? "").trim();
                if (value === MASK && secret) return;
                secret = value.includes("•") ? MASK : value;
                originalSetter?.call(this, secret ? MASK : "");
                pending = undefined;
            },
        });
        widget.value = initial;
        widget.serializeValue = async () => {
            if (!secret || secret === MASK || secret.startsWith(PREFIX)) return secret;
            // 同一输入复用密文，避免随机填充使宿主缓存失效。变更地址不会重绑旧密钥。
            const endpoint = String(base.value).trim().replace(/\/+$/, "");
            const current = pending ??= encryptKey(secret, endpoint);
            try {
                const encrypted = await current;
                if (pending !== current) throw new Error("API Key 已更改，请重新排队");
                secret = encrypted;
                return encrypted;
            } catch (error) {
                if (pending === current) pending = undefined;
                throw error;
            }
        };
    },
});
