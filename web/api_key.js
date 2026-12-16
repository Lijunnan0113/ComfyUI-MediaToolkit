import { app } from "../../scripts/app.js";

const MASK_HEAD = 6;
const MASK_TAIL = 6;

function maskKey(value) {
    const text = String(value ?? "");
    if (!text) return "";
    if (text.length <= MASK_HEAD + MASK_TAIL) return "•".repeat(text.length);
    return text.slice(0, MASK_HEAD) + "•".repeat(text.length - MASK_HEAD - MASK_TAIL) + text.slice(-MASK_TAIL);
}

app.registerExtension({
    name: "MediaToolkit.ImageApiKey",

    async nodeCreated(node) {
        if (node.comfyClass !== "MediaToolkit_GenerateImageByAPI") return;

        await new Promise(r => setTimeout(r, 100));

        const apikey = node.widgets?.find(w => w.name === "api_key");
        if (!apikey) return;

        // ── apikey 密码遮盖（参照 ComfyUI-relayapi 的 _realKey / callback / serializeValue）──
        apikey._realKey = apikey.value || "";
        apikey._editing = false;
        if (apikey._realKey) apikey.value = maskKey(apikey._realKey);

        const origCallback = apikey.callback;
        apikey.callback = function (v) {
            if (v === "" || v === null || v === undefined) {
                apikey._realKey = "";
            } else if (!String(v).includes("•")) {
                apikey._realKey = String(v);
            }
            // Vue 画布每次按键都会回调：编辑期间保持输入框显示正在输入的值，结束编辑后再写回遮罩。
            if (!apikey._editing && !String(apikey.value).includes("•")) {
                apikey.value = maskKey(apikey._realKey);
            }
            if (origCallback) origCallback.call(this, apikey._realKey);
        };

        apikey.serializeValue = function () {
            return apikey._realKey;
        };

        const commit = (value) => {
            const text = String(value ?? "");
            if (!text.trim()) {
                apikey._realKey = "";
                apikey.value = "";
                return;
            }
            apikey._realKey = text;
            apikey.value = maskKey(text);
        };

        const bindInput = (el) => {
            if (!el || el._mtkApiKeyBound) return;
            el._mtkApiKeyBound = true;
            el.type = "password";
            el.autocomplete = "off";
            el.addEventListener("focus", () => {
                apikey._editing = true;
                el.value = apikey._realKey;
            });
            el.addEventListener("paste", (event) => {
                const text = event.clipboardData?.getData("text/plain");
                if (!text) return;
                event.preventDefault();
                apikey._editing = true;
                commit(text);
                el.value = apikey.value;
            });
            el.addEventListener("blur", () => {
                apikey._editing = false;
                const text = el.value;
                if (text === "") apikey._realKey = "";
                else if (!text.includes("•")) apikey._realKey = text;
                apikey.value = maskKey(apikey._realKey);
            });
        };

        const findVueInput = () => {
            if (apikey.inputEl) return apikey.inputEl;
            if (apikey.element?.querySelector) {
                const input = apikey.element.querySelector("input");
                if (input) return input;
            }
            const body = document.querySelector(`[data-testid="node-body-${node.id}"]`);
            return body?.querySelector?.('input[aria-label="api_key"]') || null;
        };

        const bindIfReady = () => {
            const input = findVueInput();
            if (!input) return false;
            bindInput(input);
            return true;
        };
        if (!bindIfReady()) {
            let tries = 0;
            const timer = setInterval(() => {
                if (bindIfReady() || ++tries >= 40) clearInterval(timer);
            }, 250);
        }

        // 经典画布：沿用宿主弹窗确认，弹窗内粘贴整栏替换旧遮罩。
        apikey.onClick = ({ canvas, e }) => {
            let pasted = false;
            const dialog = canvas.prompt("API Key", apikey.value, (value) => {
                if (value != null && (pasted || value !== apikey.value)) commit(value);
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
    },
});
