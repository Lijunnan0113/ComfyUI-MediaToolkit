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
        // 控件值（widget.value）始终只保存遮罩；明文只存在于输入元素与内存态 _realKey，
        // 避免编辑期间工作流序列化或队列元数据写入明文。
        apikey._realKey = apikey.value || "";
        if (apikey._realKey) apikey.value = maskKey(apikey._realKey);

        const origCallback = apikey.callback;
        apikey.callback = function (v) {
            if (v === "" || v === null || v === undefined) {
                apikey._realKey = "";
            } else if (!String(v).includes("•")) {
                apikey._realKey = String(v);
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

        let boundInput = null;

        const bindInput = (el) => {
            if (!el || el._mtkApiKeyBound) return;
            el._mtkApiKeyBound = true;
            boundInput = el;
            el.type = "password";
            el.autocomplete = "off";
            el.addEventListener("focus", () => {
                el.value = apikey._realKey;
            });
            el.addEventListener("blur", () => {
                const text = el.value;
                if (text === "") apikey._realKey = "";
                else if (!text.includes("•")) apikey._realKey = text;
                apikey.value = maskKey(apikey._realKey);
                el.value = apikey.value;
            });
        };

        // Vue 画布每次按键都会把 DOM 值写入响应式控件状态并回调；在捕获阶段拦截输入与粘贴，
        // 只更新内存态 _realKey，让 widget.value 保持遮罩。绑定随 Vue 节点折叠/展开重建。
        const onDocumentInput = (event) => {
            if (!boundInput || event.target !== boundInput) return;
            event.stopImmediatePropagation();
            const text = boundInput.value;
            if (text === "") apikey._realKey = "";
            else if (!text.includes("•")) apikey._realKey = text;
        };
        const onDocumentPaste = (event) => {
            if (!boundInput || event.target !== boundInput) return;
            const text = event.clipboardData?.getData("text/plain");
            if (!text) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            apikey._realKey = text;
            boundInput.value = text;
        };
        document.addEventListener("input", onDocumentInput, true);
        document.addEventListener("paste", onDocumentPaste, true);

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
            if (!input) {
                if (boundInput && !boundInput.isConnected) boundInput = null;
                return false;
            }
            if (input !== boundInput || !input._mtkApiKeyBound) {
                boundInput = input;
                bindInput(input);
            }
            return true;
        };
        bindIfReady();
        const timer = setInterval(bindIfReady, 500);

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

        node._mtkApiKeyCleanup = () => {
            clearInterval(timer);
            document.removeEventListener("input", onDocumentInput, true);
            document.removeEventListener("paste", onDocumentPaste, true);
        };
    },
});
