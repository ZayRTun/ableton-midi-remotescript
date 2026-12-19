import Foundation
import CoreMIDI
import Darwin

// F1Relay: forwards CoreMIDI messages from one IAC bus to another with fresh
// host timestamps. Live's Remote Script send_midi() emits timestamp 0 packets,
// which Live itself ignores when they loop back through an IAC input port.

func displayName(_ object: MIDIObjectRef) -> String {
    var value: Unmanaged<CFString>?
    if MIDIObjectGetStringProperty(object, kMIDIPropertyDisplayName, &value) == noErr,
       let cf = value?.takeRetainedValue() {
        return cf as String
    }
    return ""
}

func endpoint(named selector: String, source: Bool) -> MIDIEndpointRef {
    let count = source ? MIDIGetNumberOfSources() : MIDIGetNumberOfDestinations()
    for index in 0..<count {
        let endpoint = source ? MIDIGetSource(index) : MIDIGetDestination(index)
        if displayName(endpoint).contains(selector) {
            return endpoint
        }
    }
    return 0
}

final class Relay {
    let sourceSelector: String
    let destinationSelector: String
    var client = MIDIClientRef()
    var inputPort = MIDIPortRef()
    var outputPort = MIDIPortRef()
    var sourceID = MIDIEndpointRef()
    var destinationID = MIDIEndpointRef()

    init(sourceSelector: String, destinationSelector: String) {
        self.sourceSelector = sourceSelector
        self.destinationSelector = destinationSelector
    }

    func send(_ bytes: [UInt8]) {
        guard !bytes.isEmpty, bytes.count <= 256 else { return }
        var packet = MIDIPacket()
        packet.timeStamp = mach_absolute_time()
        packet.length = UInt16(bytes.count)
        let padded = bytes + [0, 0, 0]
        packet.data.0 = padded[0]
        packet.data.1 = padded[1]
        packet.data.2 = padded[2]
        var list = MIDIPacketList(numPackets: 1, packet: packet)
        let status = MIDISend(outputPort, destinationID, &list)
        if status != noErr {
            print("F1Relay: MIDISend error \(status)")
            fflush(stdout)
        }
    }

    func run() {
        let clientStatus = MIDIClientCreateWithBlock("F1Relay" as CFString, &client) { _ in }
        guard clientStatus == noErr else {
            print("F1Relay: MIDIClientCreate error \(clientStatus)")
            return
        }

        while sourceID == 0 || destinationID == 0 {
            sourceID = endpoint(named: sourceSelector, source: true)
            destinationID = endpoint(named: destinationSelector, source: false)
            if sourceID == 0 || destinationID == 0 {
                print("F1Relay: waiting for source '\(sourceSelector)' / destination '\(destinationSelector)'")
                fflush(stdout)
                Thread.sleep(forTimeInterval: 1.0)
            }
        }
        let outStatus = MIDIOutputPortCreate(client, "F1RelayOut" as CFString, &outputPort)
        guard outStatus == noErr else {
            print("F1Relay: MIDIOutputPortCreate error \(outStatus)")
            return
        }
        let inStatus = MIDIInputPortCreateWithBlock(client, "F1RelayIn" as CFString, &inputPort) { [weak self] packetList, _ in
            guard let self = self else { return }
            let packets = packetList.pointee
            var packet = packets.packet
            for _ in 0..<packets.numPackets {
                let length = Int(packet.length)
                if length > 0 && length <= 256 {
                    let bytes = withUnsafeBytes(of: packet.data) { raw -> [UInt8] in
                        let tuple = raw.bindMemory(to: UInt8.self)
                        return (0..<length).map { tuple[$0] }
                    }
                    self.send(bytes)
                }
                packet = MIDIPacketNext(&packet).pointee
            }
        }
        guard inStatus == noErr else {
            print("F1Relay: MIDIInputPortCreate error \(inStatus)")
            return
        }
        let connectStatus = MIDIPortConnectSource(inputPort, sourceID, nil)
        guard connectStatus == noErr else {
            print("F1Relay: MIDIPortConnectSource error \(connectStatus)")
            return
        }
        print("F1Relay: forwarding '\(sourceSelector)' -> '\(destinationSelector)'")
        fflush(stdout)
        RunLoop.current.run()
    }
}

let arguments = Array(CommandLine.arguments.dropFirst())
let sourceSelector = arguments.count > 0 ? arguments[0] : "Bus 1"
let destinationSelector = arguments.count > 1 ? arguments[1] : "from_python"
let relay = Relay(sourceSelector: sourceSelector, destinationSelector: destinationSelector)
relay.run()
