// The page's link to DimOS: topics through Desktop's zenoh-gateway (dim-app), decoded with the dimos gateway's codec.
// Every simulated run lives in its own zenoh domain, so keys are dimos-domains/<domain>/<topic>/<type>.
import { DimApp } from "https://cdn.jsdelivr.net/gh/jeff-hykin/dim-app@v0.26.0/source/dim_app.js"

const app = new DimApp({ msgDecodeEndpoint: "../../gateways/dimos/msgs.js", connectOptions: { heartbeatHz: 5 } })
let domain = "tulipulation-sim"
const keyOf = (topic, type) => `dimos-domains/${domain}/${topic}/${type ?? "*"}`

const bus = {
    app,
    setDomain(name) { domain = name },
    /** Decoded messages of a topic; returns the unsubscribe function. */
    subscribe(topic, callback, options = {}) {
        const { type, ...rest } = options
        return app.subscribeKey(keyOf(topic, type), callback, rest)
    },
    /**
     * A command publisher that is silent until put(): put(value) sends, stop() sends the stop value. The gateway
     * publishes the stop value itself if this page goes away while a command is held (deadman).
     */
    async publisher(topic, type, stopValue) {
        const msgs = await app.msgsReady
        const msgType = msgs.lookup(type)
        await app.zenoh.ready
        const key = keyOf(topic, type)
        let raw = null, armed = false
        const status = { recreated: 0, error: null, tripped: 0 }
        const stopBytes = stopValue === undefined ? null : msgType.encode(stopValue)
        // The gateway fires a publisher's deadman when this page misses heartbeats (a starved or sleeping tab): the
        // stop value is published and that publisher is "tripped" for good. A tripped (or closed, or rejected) one
        // is dropped here and a new one made at the next command, with its deadman armed again.
        const usable = () => raw && !raw.tripped && !raw.closed && raw.state !== "rejected" && raw.state !== "closed"
        const drop = () => { if (raw) { if (raw.tripped) status.tripped++; try { raw.close?.() } catch (_) { /* gone already */ } } raw = null; armed = false }
        const ensure = () => { if (raw && !usable()) { drop(); status.recreated++ } return (raw ??= app.zenoh.client.publisher(key, {})) }
        const arm = () => { if (stopBytes && !armed) { armed = true; const mine = raw; Promise.resolve().then(() => mine.setDeadman?.(stopBytes)).catch(() => { if (raw === mine) armed = false }) } }
        return {
            key,
            status,
            /**
             * Sends. Returns true; "tripped" when the gateway had fired this publisher's deadman (nothing is sent:
             * a command that was being held must not carry on by itself; the next put uses a new publisher); false
             * (with status.error) when a fresh publisher could not send either.
             */
            put(value) {
                if (raw && raw.tripped) { drop(); status.recreated++; return "tripped" }
                const bytes = msgType.encode(value)
                try { ensure().put(bytes) } catch (first) {
                    drop(); status.recreated++
                    try { ensure().put(bytes) } catch (second) { status.error = String(second && second.message || second); drop(); return false }
                }
                status.error = null
                arm()
                return true
            },
            stop() {
                if (!raw) return
                if (!usable()) { drop(); return }   // tripped: the gateway has already published the stop value
                try {
                    if (stopBytes) raw.put(stopBytes)
                    if (armed) { armed = false; Promise.resolve(raw.clearDeadman?.()).catch(() => {}) }
                } catch (_) { drop() }
            },
            /** For checks: the gateway client's publisher object. */
            _raw() { return raw },
        }
    },
    onState(listener) { return app.zenoh.onState(listener) },
}
window.tulipBus = bus
window.dispatchEvent(new Event("tulip-bus"))
