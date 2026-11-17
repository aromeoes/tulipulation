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
        const stopBytes = stopValue === undefined ? null : msgType.encode(stopValue)
        const ensure = () => (raw ??= app.zenoh.client.publisher(key, {}))
        return {
            key,
            put(value) {
                ensure().put(msgType.encode(value))
                if (stopBytes && !armed) { armed = true; Promise.resolve(raw.setDeadman?.(stopBytes)).catch(() => { armed = false }) }
            },
            stop() {
                if (!raw) return
                if (stopBytes) raw.put(stopBytes)
                if (armed) { armed = false; Promise.resolve(raw.clearDeadman?.()).catch(() => {}) }
            },
        }
    },
    onState(listener) { return app.zenoh.onState(listener) },
}
window.tulipBus = bus
window.dispatchEvent(new Event("tulip-bus"))
