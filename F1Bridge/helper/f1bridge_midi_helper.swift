import Foundation
import CoreMIDI
import Darwin

// Child helper started by F1Bridge. Reads 3-byte MIDI messages from stdin and
// sends them to an IAC destination with valid CoreMIDI timestamps.

func displayName(_ object: MIDIObjectRef) -> String {
    var value: Unmanaged<CFString>?
    if MIDIObjectGetStringProperty(object, kMIDIPropertyDisplayName, &value) == noErr,
       let cf = value?.takeRetainedValue() {
        return cf as String
    }
    return ""
}

final class Helper {
    var client = MIDIClientRef()
    var outputPort = MIDIPortRef()
    var destination = MIDIEndpointRef()
    var destinationName = ""

    func setup(destinationSubstring: String) -> Bool {
        var status = MIDIClientCreateWithBlock("F1BridgeHelper" as CFString, &client) { _ in }
        if status != noErr {
            print("ERROR client \(status)")
            fflush(stdout)
            return false
        }
        status = MIDIOutputPortCreate(client, "F1BridgeHelperOut" as CFString, &outputPort)
        if status != noErr {
            print("ERROR port \(status)")
            fflush(stdout)
            return false
        }
        let count = MIDIGetNumberOfDestinations()
        for index in 0..<count {
            let endpoint = MIDIGetDestination(index)
            let name = displayName(endpoint)
            if name.contains(destinationSubstring) {
                destination = endpoint
                destinationName = name
                return true
            }
        }
        print("ERROR destination \(destinationSubstring)")
        fflush(stdout)
        return false
    }

    func send(_ bytes: [UInt8]) {
        guard bytes.count == 3 else { return }
        var packet = MIDIPacket()
        packet.timeStamp = mach_absolute_time()
        packet.length = 3
        packet.data.0 = bytes[0]
        packet.data.1 = bytes[1]
        packet.data.2 = bytes[2]
        var list = MIDIPacketList(numPackets: 1, packet: packet)
        let status = MIDISend(outputPort, destination, &list)
        if status != noErr {
            print("ERROR send \(status)")
            fflush(stdout)
        }
    }

    func run() {
        let input = FileHandle.standardInput
        while true {
            let data = input.readData(ofLength: 3)
            if data.count < 3 { break }
            send([UInt8](data))
        }
    }
}

let destinationSubstring = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "from_python"
let helper = Helper()
if helper.setup(destinationSubstring: destinationSubstring) {
    print("READY \(helper.destinationName)")
    fflush(stdout)
    helper.run()
} else {
    exit(1)
}
