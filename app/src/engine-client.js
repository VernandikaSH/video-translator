/**
 * EngineClient - pembungkus tipis di atas WebSocket untuk bicara ke
 * engine Python (ws://127.0.0.1:8765).
 *
 * Dipakai oleh control.html, overlay-caption.html, dan overlay-hud.html
 * supaya logika koneksi tidak perlu ditulis ulang di tiap window.
 */
class EngineClient {
  constructor({ onState, onCaption, onError, onConnectionChange, onStyle } = {}) {
    this.url = "ws://127.0.0.1:8765";
    this.socket = null;
    this.onState = onState || (() => {});
    this.onCaption = onCaption || (() => {});
    this.onError = onError || (() => {});
    this.onConnectionChange = onConnectionChange || (() => {});
    this.onStyle = onStyle || (() => {});
    this._reconnectTimer = null;
  }

  connect() {
    this.socket = new WebSocket(this.url);

    this.socket.addEventListener("open", () => {
      this.onConnectionChange(true);
    });

    this.socket.addEventListener("close", () => {
      this.onConnectionChange(false);
      // Engine mungkin belum jalan / baru restart - coba lagi tiap 2 detik.
      this._reconnectTimer = setTimeout(() => this.connect(), 2000);
    });

    this.socket.addEventListener("error", () => {
      this.socket.close();
    });

    this.socket.addEventListener("message", (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch {
        return;
      }

      if (payload.type === "state") {
        this.onState(payload.state);
      } else if (payload.type === "caption") {
        this.onCaption(payload.text);
      } else if (payload.type === "error") {
        this.onError(payload.message);
      } else if (payload.type === "style") {
        this.onStyle(payload);
      }
    });
  }

  _send(command, extra = {}) {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({ command, ...extra }));
    }
  }

  start(targetLang) {
    this._send("start", { target_lang: targetLang });
  }

  pause() {
    this._send("pause");
  }

  resume() {
    this._send("resume");
  }

  stop() {
    this._send("stop");
  }

  updateStyle(fontSize, overlayOpacity) {
    this._send("update_style", { font_size: fontSize, overlay_opacity: overlayOpacity });
  }
}