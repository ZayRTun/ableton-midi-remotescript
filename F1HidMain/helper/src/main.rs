//! Dumb HID bridge helper for F1HidMain.
//!
//! Owns the Kontrol F1 USB HID device and bridges it to the Live script:
//!
//! - **Input:** 22-byte HID reports are decoded and sent as MIDI CCs on a
//!   fixed single map (default channel 12 zero-based) to a CoreMIDI
//!   destination (default `IAC Driver Bus 1`). SHIFT is a normal button.
//!   Knobs and faders are sent as 14-bit MSB/LSB CC pairs
//!   (`raw12 << 2`); pads, buttons and the encoder are 7-bit.
//! - **Output:** the script writes line commands to the helper's stdin;
//!   the helper keeps one 81-byte output frame, coalesces writes at the
//!   configured FPS (default 60, `--fps 30` fallback), resends the frame
//!   after every input report, and writes a keepalive every second.
//!
//! Hotplug is handled internally: the helper waits for the F1, attaches
//! when present, releases held CCs (sends CC 0) on removal, and resumes on
//! reconnect. Lights are cleared on exit, `quit`, stdin close and signals.

use std::collections::HashMap;
use std::ffi::{c_void, CStr, CString};
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicBool, AtomicPtr, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

type CFAllocatorRef = *const c_void;
type CFIndex = isize;
type Boolean = u8;
type CFTimeInterval = f64;
type CFRunLoopRef = *mut c_void;

#[repr(C)]
struct __CFString {
    _private: [u8; 0],
}

type CFStringRef = *const __CFString;
type CFRunLoopMode = CFStringRef;
type CFTypeRef = *const c_void;
type CFNumberRef = *const c_void;
type CFDictionaryRef = *const c_void;
type CFSetRef = *const c_void;

type IOReturn = i32;
type IOOptionBits = u32;
type IOHIDManagerRef = *mut c_void;
type IOHIDDeviceRef = *mut c_void;

type MIDIClientRef = u32;
type MIDIPortRef = u32;
type MIDIEndpointRef = u32;
type OSStatus = i32;
type MIDITimeStamp = u64;

const VENDOR_ID: i32 = 0x17CC;
const PRODUCT_ID: i32 = 0x1120;
const INPUT_REPORT_LEN: usize = 22;
const OUTPUT_REPORT_LEN: usize = 81;
const OUTPUT_REPORT_ID: u8 = 0x80;
const KCF_UTF8: u32 = 0x0800_0100;
const KCF_NUMBER_SINT32: CFIndex = 3;
const IO_HID_REPORT_TYPE_OUTPUT: u32 = 1;
const IO_HID_REPORT_TYPE_INPUT: u32 = 0;
const IO_HID_OPTIONS_SEIZE: u32 = 0x01;
const IO_HID_REQUEST_TYPE_LISTEN_EVENT: u32 = 1;
const IO_RETURN_SUCCESS: IOReturn = 0;
const KEEPALIVE_INTERVAL: Duration = Duration::from_millis(1000);
// Upper bound on one run-loop wait. Frame and keepalive deadlines are
// computed exactly; the cap only bounds exit/signal latency. Stdin
// commands wake the loop directly so frame writes land on their deadline
// instead of quantizing to a fixed polling slice.
const MAX_LOOP_WAIT: Duration = Duration::from_millis(10);
// Coalesce high-rate HID knob/fader changes before sending MIDI so Live's
// main thread is not flooded by 12-bit report-rate CC pairs.
const ANALOG_MIDI_INTERVAL: Duration = Duration::from_millis(16);

const DEFAULT_MIDI_DESTINATION: &str = "IAC Driver Bus 1";
const DEFAULT_CHANNEL: u8 = 12;
const DEFAULT_FPS: u32 = 60;
const MAX_FPS: u32 = 240;

// Fixed input MIDI map (channel 12 zero-based by default).
const PAD_BASE_CC: u8 = 20; // pads 0-15 -> CC 20-35 (top-left row-major)
const ENCODER_TURN_CC: u8 = 60;
const KNOB_MSB_BASE_CC: u8 = 70; // knobs 0-3 -> MSB 70-73
const KNOB_LSB_BASE_CC: u8 = 86; // knobs 0-3 -> LSB 86-89
const FADER_MSB_BASE_CC: u8 = 74; // faders 0-3 -> MSB 74-77
const FADER_LSB_BASE_CC: u8 = 90; // faders 0-3 -> LSB 90-93

const BTN_SHIFT: u16 = 1 << 0;
const BTN_REVERSE: u16 = 1 << 1;
const BTN_TYPE: u16 = 1 << 2;
const BTN_SIZE: u16 = 1 << 3;
const BTN_BROWSE: u16 = 1 << 4;
const BTN_ENCODER_PUSH: u16 = 1 << 5;
const BTN_BOTTOM1: u16 = 1 << 6;
const BTN_BOTTOM2: u16 = 1 << 7;
const BTN_BOTTOM3: u16 = 1 << 8;
const BTN_BOTTOM4: u16 = 1 << 9;
const BTN_SYNC: u16 = 1 << 10;
const BTN_QUANT: u16 = 1 << 11;
const BTN_CAPTURE: u16 = 1 << 12;

// flag, name, CC (SHIFT is a normal button: CC 47).
const BUTTON_MAP: &[(u16, &str, u8)] = &[
    (BTN_SYNC, "sync", 40),
    (BTN_QUANT, "quant", 41),
    (BTN_CAPTURE, "capture", 42),
    (BTN_REVERSE, "reverse", 43),
    (BTN_TYPE, "type", 44),
    (BTN_SIZE, "size", 45),
    (BTN_BROWSE, "browse", 46),
    (BTN_SHIFT, "shift", 47),
    (BTN_BOTTOM1, "s1", 48),
    (BTN_BOTTOM2, "s2", 49),
    (BTN_BOTTOM3, "s3", 50),
    (BTN_BOTTOM4, "s4", 51),
    (BTN_ENCODER_PUSH, "encoder_push", 52),
];

static SIGNAL_STOP: AtomicBool = AtomicBool::new(false);

extern "C" {
    fn signal(sig: i32, handler: usize) -> usize;
    fn mach_absolute_time() -> u64;
}

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFStringCreateWithCString(
        alloc: CFAllocatorRef,
        c_str: *const i8,
        encoding: u32,
    ) -> CFStringRef;
    fn CFStringGetCString(
        the_string: CFStringRef,
        buffer: *mut i8,
        buffer_size: CFIndex,
        encoding: u32,
    ) -> Boolean;
    fn CFStringGetTypeID() -> usize;
    fn CFNumberCreate(
        alloc: CFAllocatorRef,
        the_type: CFIndex,
        value_ptr: *const c_void,
    ) -> CFNumberRef;
    fn CFNumberGetValue(
        number: CFNumberRef,
        the_type: CFIndex,
        value_ptr: *mut c_void,
    ) -> Boolean;
    fn CFNumberGetTypeID() -> usize;
    fn CFGetTypeID(cf: CFTypeRef) -> usize;
    fn CFDictionaryCreate(
        alloc: CFAllocatorRef,
        keys: *const *const c_void,
        values: *const *const c_void,
        num_values: CFIndex,
        key_callbacks: *const c_void,
        value_callbacks: *const c_void,
    ) -> CFDictionaryRef;
    fn CFSetGetCount(the_set: CFSetRef) -> CFIndex;
    fn CFSetGetValues(the_set: CFSetRef, values: *mut *const c_void);
    fn CFRelease(cf: CFTypeRef);
    fn CFRunLoopGetCurrent() -> CFRunLoopRef;
    fn CFRunLoopRunInMode(
        mode: CFRunLoopMode,
        seconds: CFTimeInterval,
        return_after_source_handled: Boolean,
    ) -> i32;
    fn CFRunLoopWakeUp(run_loop: CFRunLoopRef);
    static kCFRunLoopDefaultMode: CFStringRef;
    static kCFTypeDictionaryKeyCallBacks: u8;
    static kCFTypeDictionaryValueCallBacks: u8;
}

#[link(name = "IOKit", kind = "framework")]
extern "C" {
    fn IOHIDManagerCreate(alloc: CFAllocatorRef, options: IOOptionBits) -> IOHIDManagerRef;
    fn IOHIDManagerSetDeviceMatching(manager: IOHIDManagerRef, matching: CFDictionaryRef);
    fn IOHIDManagerRegisterDeviceMatchingCallback(
        manager: IOHIDManagerRef,
        callback: IOHIDDeviceCallback,
        context: *mut c_void,
    );
    fn IOHIDManagerRegisterDeviceRemovalCallback(
        manager: IOHIDManagerRef,
        callback: IOHIDDeviceCallback,
        context: *mut c_void,
    );
    fn IOHIDManagerScheduleWithRunLoop(
        manager: IOHIDManagerRef,
        run_loop: CFRunLoopRef,
        run_loop_mode: CFStringRef,
    );
    fn IOHIDManagerOpen(manager: IOHIDManagerRef, options: IOOptionBits) -> IOReturn;
    fn IOHIDManagerCopyDevices(manager: IOHIDManagerRef) -> CFSetRef;
    fn IOHIDDeviceOpen(device: IOHIDDeviceRef, options: IOOptionBits) -> IOReturn;
    fn IOHIDDeviceGetProperty(device: IOHIDDeviceRef, key: CFStringRef) -> CFTypeRef;
    fn IOHIDDeviceSetReport(
        device: IOHIDDeviceRef,
        report_type: u32,
        report_id: CFIndex,
        report: *const u8,
        report_length: CFIndex,
    ) -> IOReturn;
    fn IOHIDDeviceRegisterInputReportCallback(
        device: IOHIDDeviceRef,
        report: *mut u8,
        report_length: CFIndex,
        callback: IOHIDReportCallback,
        context: *mut c_void,
    );
    fn IOHIDRequestAccess(request_type: u32) -> bool;
}

#[link(name = "CoreMIDI", kind = "framework")]
extern "C" {
    fn MIDIClientCreate(
        name: CFStringRef,
        notify_proc: *const c_void,
        notify_ref_con: *mut c_void,
        out_client: *mut MIDIClientRef,
    ) -> OSStatus;
    fn MIDIOutputPortCreate(
        client: MIDIClientRef,
        port_name: CFStringRef,
        out_port: *mut MIDIPortRef,
    ) -> OSStatus;
    fn MIDIGetNumberOfDestinations() -> usize;
    fn MIDIGetDestination(index: usize) -> MIDIEndpointRef;
    fn MIDIObjectGetStringProperty(
        obj: u32,
        property_id: CFStringRef,
        out_string: *mut CFStringRef,
    ) -> OSStatus;
    fn MIDISend(port: MIDIPortRef, dest: MIDIEndpointRef, pktlist: *const c_void) -> OSStatus;
    fn MIDIPacketListInit(pktlist: *mut c_void) -> *mut c_void;
    fn MIDIPacketListAdd(
        pktlist: *mut c_void,
        list_size: usize,
        cur_packet: *mut c_void,
        time: MIDITimeStamp,
        n_data: usize,
        data: *const u8,
    ) -> *mut c_void;
    static kMIDIPropertyDisplayName: CFStringRef;
}

type IOHIDReportCallback = extern "C" fn(
    context: *mut c_void,
    result: IOReturn,
    sender: *mut c_void,
    report_type: u32,
    report_id: u32,
    report: *mut u8,
    report_length: CFIndex,
);

type IOHIDDeviceCallback = extern "C" fn(
    context: *mut c_void,
    result: IOReturn,
    sender: *mut c_void,
    device: IOHIDDeviceRef,
);

#[derive(Clone, Copy, PartialEq, Eq, Debug, Default)]
struct InputState {
    pads: u16,
    buttons: u16,
    encoder: u8,
    knobs: [u16; 4],
    faders: [u16; 4],
}

fn pad_bit(pads: u16, index: usize) -> bool {
    index < 16 && (pads & (0x8000u16 >> index)) != 0
}

fn with_id(id: u8, raw: &[u8]) -> Vec<u8> {
    if raw.len() == INPUT_REPORT_LEN && raw.first() == Some(&id) {
        raw.to_vec()
    } else {
        let mut v = Vec::with_capacity(raw.len() + 1);
        v.push(id);
        v.extend_from_slice(raw);
        v
    }
}

fn decode_input(b: &[u8]) -> Option<InputState> {
    if b.len() < INPUT_REPORT_LEN || b[0] != 0x01 {
        return None;
    }
    let pads = ((b[1] as u16) << 8) | b[2] as u16;
    let mut buttons = 0u16;
    let b3 = b[3];
    if b3 & 0x80 != 0 {
        buttons |= BTN_SHIFT;
    }
    if b3 & 0x40 != 0 {
        buttons |= BTN_REVERSE;
    }
    if b3 & 0x20 != 0 {
        buttons |= BTN_TYPE;
    }
    if b3 & 0x10 != 0 {
        buttons |= BTN_SIZE;
    }
    if b3 & 0x08 != 0 {
        buttons |= BTN_BROWSE;
    }
    if b3 & 0x04 != 0 {
        buttons |= BTN_ENCODER_PUSH;
    }
    let b4 = b[4];
    if b4 & 0x80 != 0 {
        buttons |= BTN_BOTTOM1;
    }
    if b4 & 0x40 != 0 {
        buttons |= BTN_BOTTOM2;
    }
    if b4 & 0x20 != 0 {
        buttons |= BTN_BOTTOM3;
    }
    if b4 & 0x10 != 0 {
        buttons |= BTN_BOTTOM4;
    }
    if b4 & 0x08 != 0 {
        buttons |= BTN_SYNC;
    }
    if b4 & 0x04 != 0 {
        buttons |= BTN_QUANT;
    }
    if b4 & 0x02 != 0 {
        buttons |= BTN_CAPTURE;
    }
    let mut knobs = [0u16; 4];
    for i in 0..4 {
        let lo = b[6 + 2 * i] as u16;
        let hi = b[7 + 2 * i] as u16;
        knobs[i] = (lo | (hi << 8)) & 0x0FFF;
    }
    let mut faders = [0u16; 4];
    for i in 0..4 {
        let lo = b[14 + 2 * i] as u16;
        let hi = b[15 + 2 * i] as u16;
        faders[i] = (lo | (hi << 8)) & 0x0FFF;
    }
    Some(InputState {
        pads,
        buttons,
        encoder: b[5],
        knobs,
        faders,
    })
}

// -- fixed input MIDI encoding -------------------------------------------

fn pad_cc(index: usize) -> u8 {
    (PAD_BASE_CC as usize + index) as u8
}

fn knob_msb_cc(index: usize) -> u8 {
    (KNOB_MSB_BASE_CC as usize + index) as u8
}

fn knob_lsb_cc(index: usize) -> u8 {
    (KNOB_LSB_BASE_CC as usize + index) as u8
}

fn fader_msb_cc(index: usize) -> u8 {
    (FADER_MSB_BASE_CC as usize + index) as u8
}

fn fader_lsb_cc(index: usize) -> u8 {
    (FADER_LSB_BASE_CC as usize + index) as u8
}

fn encoder_delta(prev: u8, next: u8) -> i32 {
    let diff = (next as i32 - prev as i32 + 128).rem_euclid(256) - 128;
    diff.clamp(-63, 63)
}

/// Relative encoder CC value: 1-63 clockwise, 65-127 counter-clockwise.
fn encoder_relative_cc(delta: i32) -> u8 {
    if delta >= 0 {
        delta as u8
    } else {
        (128 + delta) as u8
    }
}

/// Scale a 12-bit HID value to the 14-bit MIDI pair value.
fn scale14(raw12: u16) -> u16 {
    (raw12 & 0x0FFF) << 2
}

/// Split a 14-bit value into its (MSB, LSB) CC values.
fn cc14_pair(value14: u16) -> (u8, u8) {
    (((value14 >> 7) & 0x7F) as u8, (value14 & 0x7F) as u8)
}

/// Latest 14-bit value per analog control; emits only on change.
struct Analog14 {
    values: [u16; 4],
}

impl Analog14 {
    fn new() -> Self {
        // u16::MAX is an impossible 14-bit value: the first real report
        // (when not primed by attach) still emits.
        Self {
            values: [u16::MAX; 4],
        }
    }

    fn prime(&mut self, index: usize, raw12: u16) {
        if index < 4 {
            self.values[index] = scale14(raw12);
        }
    }

    fn update(&mut self, index: usize, raw12: u16) -> Option<u16> {
        if index >= 4 {
            return None;
        }
        let value = scale14(raw12);
        if self.values[index] == value {
            return None;
        }
        self.values[index] = value;
        Some(value)
    }
}

// -- output frame ----------------------------------------------------------

const FRAME_DIGIT_BASE: [usize; 2] = [9, 1]; // [left, right] first byte (dot)

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum PulseTarget {
    Pad(usize),
    Led(usize),
    Button { offset: usize, bit: usize },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct PulseScopes {
    pads: bool,
    leds: bool,
    buttons: bool,
}

impl PulseScopes {
    fn all() -> Self {
        PulseScopes {
            pads: true,
            leds: true,
            buttons: true,
        }
    }

    fn covers(&self, target: PulseTarget) -> bool {
        match target {
            PulseTarget::Pad(_) => self.pads,
            PulseTarget::Led(_) => self.leds,
            PulseTarget::Button { .. } => self.buttons,
        }
    }
}

// Named top-button LEDs addressable by btnpulse. The bit index is the
// position in this table and drives the button edge mask.
const BUTTON_LED_PULSE_TARGETS: [(&str, usize); 8] = [
    ("sync", 24),
    ("quant", 23),
    ("capture", 22),
    ("reverse", 20),
    ("type", 19),
    ("size", 18),
    ("browse", 17),
    ("shift", 21),
];

fn button_pulse_target(name: &str) -> Option<(usize, usize)> {
    BUTTON_LED_PULSE_TARGETS
        .iter()
        .position(|entry| entry.0 == name)
        .map(|index| (BUTTON_LED_PULSE_TARGETS[index].1, index))
}

#[derive(Clone, Copy, Debug)]
struct FlashPulse {
    target: PulseTarget,
    start: Instant,
    end: Instant,
    // Pad pulses carry RGB; LED pulses carry one brightness in `r`.
    r: u8,
    g: u8,
    b: u8,
}

#[derive(Clone)]
struct FrameState {
    bytes: [u8; OUTPUT_REPORT_LEN],
    dirty: bool,
    pulses: Vec<FlashPulse>,
}

impl FrameState {
    fn new() -> Self {
        let mut bytes = [0u8; OUTPUT_REPORT_LEN];
        bytes[0] = OUTPUT_REPORT_ID;
        Self {
            bytes,
            dirty: false,
            pulses: Vec::new(),
        }
    }

    fn clear(&mut self) {
        self.bytes[1..].fill(0);
        self.pulses.clear();
        self.dirty = true;
    }

    fn set_pad(&mut self, index: usize, r: u8, g: u8, b: u8) {
        if index >= 16 {
            return;
        }
        let offset = 25 + 3 * index;
        self.bytes[offset] = b & 0x7F;
        self.bytes[offset + 1] = r & 0x7F;
        self.bytes[offset + 2] = g & 0x7F;
        self.dirty = true;
    }

    fn set_led(&mut self, offset: usize, value: u8) {
        if offset == 0 || offset >= OUTPUT_REPORT_LEN {
            return;
        }
        self.bytes[offset] = value & 0x7F;
        self.dirty = true;
    }

    fn set_button(&mut self, name: &str, value: u8) -> Result<(), String> {
        let offset = match name {
            "browse" => Some(17),
            "size" => Some(18),
            "type" => Some(19),
            "reverse" => Some(20),
            "shift" => Some(21),
            "capture" => Some(22),
            "quant" => Some(23),
            "sync" => Some(24),
            "bottom1" | "s1" => {
                self.set_bottom(0, value, value);
                None
            }
            "bottom2" | "s2" => {
                self.set_bottom(1, value, value);
                None
            }
            "bottom3" | "s3" => {
                self.set_bottom(2, value, value);
                None
            }
            "bottom4" | "s4" => {
                self.set_bottom(3, value, value);
                None
            }
            _ => return Err(format!("unknown button LED: {}", name)),
        };
        if let Some(o) = offset {
            self.set_led(o, value);
        }
        Ok(())
    }

    fn set_bottom(&mut self, index: usize, a: u8, b: u8) {
        if index >= 4 {
            return;
        }
        let offset = 73 + 2 * (3 - index);
        self.bytes[offset] = a & 0x7F;
        self.bytes[offset + 1] = b & 0x7F;
        self.dirty = true;
    }

    fn add_pulse_at(
        &mut self,
        start: Instant,
        duration: Duration,
        target: PulseTarget,
        r: u8,
        g: u8,
        b: u8,
    ) {
        match target {
            PulseTarget::Pad(index) if index >= 16 => return,
            PulseTarget::Led(index) if index >= 4 => return,
            PulseTarget::Button { offset, .. } if offset == 0 || offset >= OUTPUT_REPORT_LEN => {
                return
            }
            _ => {}
        }
        let end = start + duration.max(Duration::from_millis(1));
        self.pulses.push(FlashPulse {
            target,
            start,
            end,
            r: r & 0x7F,
            g: g & 0x7F,
            b: b & 0x7F,
        });
        self.dirty = true;
    }

    fn add_pulse(
        &mut self,
        delay: Duration,
        duration: Duration,
        target: PulseTarget,
        r: u8,
        g: u8,
        b: u8,
    ) {
        self.add_pulse_at(Instant::now() + delay, duration, target, r, g, b);
    }

    fn clear_pulses(
        &mut self,
        now: Instant,
        include_active: bool,
        scopes: PulseScopes,
    ) {
        self.pulses.retain(|pulse| {
            if !scopes.covers(pulse.target) {
                return true;
            }
            if include_active {
                return false;
            }
            pulse.start <= now && now < pulse.end
        });
        self.dirty = true;
    }

    fn refresh_pulses(&mut self, now: Instant) -> bool {
        self.pulses.retain(|pulse| now < pulse.end);
        self.pulses
            .iter()
            .any(|pulse| pulse.start <= now && now < pulse.end)
    }

    fn pulse_mask(&self, now: Instant) -> u16 {
        let mut mask = 0u16;
        for pulse in &self.pulses {
            if let PulseTarget::Pad(pad) = pulse.target {
                if pulse.start <= now && now < pulse.end {
                    mask |= 1u16 << pad;
                }
            }
        }
        mask
    }

    fn led_mask(&self, now: Instant) -> u8 {
        let mut mask = 0u8;
        for pulse in &self.pulses {
            if let PulseTarget::Led(led) = pulse.target {
                if pulse.start <= now && now < pulse.end {
                    mask |= 1u8 << led;
                }
            }
        }
        mask
    }

    fn button_mask(&self, now: Instant) -> u8 {
        let mut mask = 0u8;
        for pulse in &self.pulses {
            if let PulseTarget::Button { bit, .. } = pulse.target {
                if pulse.start <= now && now < pulse.end {
                    mask |= 1u8 << bit;
                }
            }
        }
        mask
    }

    fn output_bytes(&self, now: Instant) -> [u8; OUTPUT_REPORT_LEN] {
        let mut bytes = self.bytes;
        for pulse in &self.pulses {
            if pulse.start <= now && now < pulse.end {
                match pulse.target {
                    PulseTarget::Pad(pad) => {
                        let offset = 25 + 3 * pad;
                        let base = (bytes[offset + 1], bytes[offset + 2], bytes[offset]);
                        // White is the active-selection colour; do not mask it with
                        // a playback pulse.
                        if base != (127, 127, 127) {
                            bytes[offset] = pulse.b & 0x7F;
                            bytes[offset + 1] = pulse.r & 0x7F;
                            bytes[offset + 2] = pulse.g & 0x7F;
                        }
                    }
                    PulseTarget::Led(led) => {
                        // LED pulses carry one brightness applied to both
                        // halves of the bottom LED pair.
                        let offset = 73 + 2 * (3 - led);
                        bytes[offset] = pulse.r & 0x7F;
                        bytes[offset + 1] = pulse.r & 0x7F;
                    }
                    PulseTarget::Button { offset, .. } => {
                        bytes[offset] = pulse.r & 0x7F;
                    }
                }
            }
        }
        bytes
    }

    fn next_pulse_wait(&self, now: Instant) -> Option<Duration> {
        let mut next: Option<Instant> = None;
        for pulse in &self.pulses {
            let candidate = if pulse.start > now {
                pulse.start
            } else if now < pulse.end {
                pulse.end
            } else {
                continue;
            };
            next = Some(match next {
                Some(existing) if existing <= candidate => existing,
                _ => candidate,
            });
        }
        next.map(|deadline| deadline.saturating_duration_since(now))
    }

    /// Map a 7-bit segment mask to one digit (mask bit order:
    /// g=1<<0, c=1<<1, b=1<<2, a=1<<3, f=1<<4, e=1<<5, d=1<<6).
    fn set_digit_mask(&mut self, digit: usize, mask: u8, dot: bool, value: u8) {
        if digit > 1 {
            return;
        }
        let base = FRAME_DIGIT_BASE[digit];
        self.bytes[base] = if dot { value & 0x7F } else { 0 };
        for bit in 0..7u8 {
            self.bytes[base + 1 + bit as usize] =
                if mask & (1 << bit) != 0 { value & 0x7F } else { 0 };
        }
        self.dirty = true;
    }

    fn set_display_masks(
        &mut self,
        left_mask: u8,
        right_mask: u8,
        left_dot: bool,
        right_dot: bool,
        value: u8,
    ) {
        self.set_digit_mask(0, left_mask, left_dot, value);
        self.set_digit_mask(1, right_mask, right_dot, value);
    }
}

#[derive(Debug)]
enum Command {
    Pad {
        index: usize,
        r: u8,
        g: u8,
        b: u8,
    },
    Btn {
        name: String,
        value: u8,
    },
    Bottom {
        index: usize,
        a: u8,
        b: u8,
    },
    LedPulse {
        index: usize,
        delay_ms: u64,
        duration_ms: u64,
        value: u8,
    },
    BtnPulse {
        offset: usize,
        bit: usize,
        delay_ms: u64,
        duration_ms: u64,
        value: u8,
    },
    Disp {
        left_mask: u8,
        right_mask: u8,
        left_dot: bool,
        right_dot: bool,
        brightness: u8,
    },
    Raw {
        offset: usize,
        value: u8,
    },
    Pulse {
        index: usize,
        delay_ms: u64,
        duration_ms: u64,
        r: u8,
        g: u8,
        b: u8,
    },
    PulseReplace,
    PulseClear {
        scopes: PulseScopes,
    },
    Clear,
    Resend,
    Ping,
    Quit,
}

fn parse_u8_127(s: &str, what: &str) -> Result<u8, String> {
    let v: i32 = s
        .parse()
        .map_err(|_| format!("invalid {}: {}", what, s))?;
    if !(0..=127).contains(&v) {
        return Err(format!("{} out of range: {}", what, s));
    }
    Ok(v as u8)
}

fn parse_usize_range(s: &str, min: usize, max: usize, what: &str) -> Result<usize, String> {
    let v: usize = s
        .parse()
        .map_err(|_| format!("invalid {}: {}", what, s))?;
    if v < min || v > max {
        return Err(format!("{} out of range {}..{}: {}", what, min, max, s));
    }
    Ok(v)
}

fn parse_bool01(s: &str, what: &str) -> Result<bool, String> {
    match s {
        "0" => Ok(false),
        "1" => Ok(true),
        _ => Err(format!("{} must be 0 or 1: {}", what, s)),
    }
}

fn parse_command(line: &str) -> Result<Command, String> {
    let parts: Vec<&str> = line.split_whitespace().collect();
    match parts.as_slice() {
        ["ping"] => Ok(Command::Ping),
        ["quit"] => Ok(Command::Quit),
        ["resend"] => Ok(Command::Resend),
        ["clear"] => Ok(Command::Clear),
        ["pulsereplace"] => Ok(Command::PulseReplace),
        ["pulseclear"] => Ok(Command::PulseClear {
            scopes: PulseScopes::all(),
        }),
        ["pulseclear", scopes @ ..] => {
            let mut parsed = PulseScopes {
                pads: false,
                leds: false,
                buttons: false,
            };
            if scopes.is_empty() {
                return Err("pulseclear requires a scope".to_string());
            }
            for scope in scopes {
                match *scope {
                    "all" => parsed = PulseScopes::all(),
                    "pads" => parsed.pads = true,
                    "leds" => parsed.leds = true,
                    "buttons" => parsed.buttons = true,
                    other => {
                        return Err(format!(
                            "unknown pulseclear scope: {}",
                            other
                        ))
                    }
                }
            }
            Ok(Command::PulseClear { scopes: parsed })
        }
        ["pulse", index, delay, duration, r, g, b] => {
            let delay_ms: u64 = delay
                .parse()
                .map_err(|_| format!("invalid pulse delay: {}", delay))?;
            let duration_ms: u64 = duration
                .parse()
                .map_err(|_| format!("invalid pulse duration: {}", duration))?;
            if delay_ms > 10_000 {
                return Err(format!("pulse delay out of range: {}", delay));
            }
            if !(1..=2_000).contains(&duration_ms) {
                return Err(format!("pulse duration out of range: {}", duration));
            }
            Ok(Command::Pulse {
                index: parse_usize_range(index, 0, 15, "pad index")?,
                delay_ms,
                duration_ms,
                r: parse_u8_127(r, "red")?,
                g: parse_u8_127(g, "green")?,
                b: parse_u8_127(b, "blue")?,
            })
        }
        ["ledpulse", led, delay, duration, v] => {
            let delay_ms: u64 = delay
                .parse()
                .map_err(|_| format!("invalid ledpulse delay: {}", delay))?;
            let duration_ms: u64 = duration
                .parse()
                .map_err(|_| format!("invalid ledpulse duration: {}", duration))?;
            if delay_ms > 10_000 {
                return Err(format!("ledpulse delay out of range: {}", delay));
            }
            if !(1..=2_000).contains(&duration_ms) {
                return Err(format!("ledpulse duration out of range: {}", duration));
            }
            Ok(Command::LedPulse {
                index: parse_usize_range(led, 1, 4, "bottom LED index")? - 1,
                delay_ms,
                duration_ms,
                value: parse_u8_127(v, "brightness")?,
            })
        }
        ["btnpulse", name, delay, duration, v] => {
            let delay_ms: u64 = delay
                .parse()
                .map_err(|_| format!("invalid btnpulse delay: {}", delay))?;
            let duration_ms: u64 = duration
                .parse()
                .map_err(|_| format!("invalid btnpulse duration: {}", duration))?;
            if delay_ms > 10_000 {
                return Err(format!("btnpulse delay out of range: {}", delay));
            }
            if !(1..=2_000).contains(&duration_ms) {
                return Err(format!("btnpulse duration out of range: {}", duration));
            }
            let target = button_pulse_target(&name.to_ascii_lowercase())
                .ok_or_else(|| format!("unknown btnpulse button: {}", name))?;
            Ok(Command::BtnPulse {
                offset: target.0,
                bit: target.1,
                delay_ms,
                duration_ms,
                value: parse_u8_127(v, "brightness")?,
            })
        }
        ["pad", i, r, g, b] => Ok(Command::Pad {
            index: parse_usize_range(i, 0, 15, "pad index")?,
            r: parse_u8_127(r, "red")?,
            g: parse_u8_127(g, "green")?,
            b: parse_u8_127(b, "blue")?,
        }),
        ["btn", name, v] => Ok(Command::Btn {
            name: name.to_ascii_lowercase(),
            value: parse_u8_127(v, "brightness")?,
        }),
        ["bottom", i, a, b] => Ok(Command::Bottom {
            index: parse_usize_range(i, 1, 4, "bottom button")? - 1,
            a: parse_u8_127(a, "led a")?,
            b: parse_u8_127(b, "led b")?,
        }),
        ["disp", lm, rm, ld, rd, v] => Ok(Command::Disp {
            left_mask: parse_u8_127(lm, "left mask")?,
            right_mask: parse_u8_127(rm, "right mask")?,
            left_dot: parse_bool01(ld, "left dot")?,
            right_dot: parse_bool01(rd, "right dot")?,
            brightness: parse_u8_127(v, "brightness")?,
        }),
        ["raw", offset, v] => Ok(Command::Raw {
            offset: parse_usize_range(offset, 1, OUTPUT_REPORT_LEN - 1, "offset")?,
            value: parse_u8_127(v, "brightness")?,
        }),
        _ => Err(format!("malformed command: {}", line)),
    }
}

fn apply_command(frame: &mut FrameState, cmd: &Command) -> Result<(), String> {
    match cmd {
        Command::Pad {
            index,
            r,
            g,
            b,
        } => frame.set_pad(*index, *r, *g, *b),
        Command::Btn { name, value } => frame.set_button(name, *value)?,
        Command::Bottom { index, a, b } => frame.set_bottom(*index, *a, *b),
        Command::Disp {
            left_mask,
            right_mask,
            left_dot,
            right_dot,
            brightness,
        } => frame.set_display_masks(
            *left_mask,
            *right_mask,
            *left_dot,
            *right_dot,
            *brightness,
        ),
        Command::Raw { offset, value } => frame.set_led(*offset, *value),
        Command::Pulse {
            index,
            delay_ms,
            duration_ms,
            r,
            g,
            b,
        } => frame.add_pulse(
            Duration::from_millis(*delay_ms),
            Duration::from_millis(*duration_ms),
            PulseTarget::Pad(*index),
            *r,
            *g,
            *b,
        ),
        Command::LedPulse {
            index,
            delay_ms,
            duration_ms,
            value,
        } => frame.add_pulse(
            Duration::from_millis(*delay_ms),
            Duration::from_millis(*duration_ms),
            PulseTarget::Led(*index),
            *value,
            0,
            0,
        ),
        Command::BtnPulse {
            offset,
            bit,
            delay_ms,
            duration_ms,
            value,
        } => frame.add_pulse(
            Duration::from_millis(*delay_ms),
            Duration::from_millis(*duration_ms),
            PulseTarget::Button {
                offset: *offset,
                bit: *bit,
            },
            *value,
            0,
            0,
        ),
        Command::PulseReplace => frame
            .clear_pulses(Instant::now(), false, PulseScopes::all()),
        Command::PulseClear { scopes } => {
            frame.clear_pulses(Instant::now(), true, *scopes)
        }
        Command::Clear => frame.clear(),
        Command::Resend | Command::Ping | Command::Quit => {}
    }
    Ok(())
}

// -- CoreMIDI output --------------------------------------------------------

struct MidiOut {
    port: MIDIPortRef,
    dest: MIDIEndpointRef,
    name: String,
}

impl MidiOut {
    fn new(destination_substring: &str) -> Result<Self, String> {
        unsafe {
            let client_name = cf_string("F1HidHelper");
            let mut client: MIDIClientRef = 0;
            let status = MIDIClientCreate(
                client_name,
                std::ptr::null(),
                std::ptr::null_mut(),
                &mut client,
            );
            if status != 0 {
                return Err(format!("MIDIClientCreate failed: {}", status));
            }
            let port_name = cf_string("F1HidHelperOut");
            let mut port: MIDIPortRef = 0;
            let status = MIDIOutputPortCreate(client, port_name, &mut port);
            if status != 0 {
                return Err(format!("MIDIOutputPortCreate failed: {}", status));
            }
            let needle = destination_substring.to_lowercase();
            let count = MIDIGetNumberOfDestinations();
            let mut available = Vec::new();
            let mut found: Option<(MIDIEndpointRef, String)> = None;
            for i in 0..count {
                let endpoint = MIDIGetDestination(i);
                let mut cf_name: CFStringRef = std::ptr::null();
                if MIDIObjectGetStringProperty(
                    endpoint,
                    kMIDIPropertyDisplayName,
                    &mut cf_name,
                ) == 0
                    && !cf_name.is_null()
                {
                    let name = cf_string_to_string(cf_name);
                    CFRelease(cf_name as CFTypeRef);
                    if name.to_lowercase().contains(&needle) {
                        found = Some((endpoint, name.clone()));
                    }
                    available.push(name);
                }
            }
            let (dest, name) = found.ok_or_else(|| {
                format!(
                    "no MIDI destination matches {:?}; available destinations: {:?}",
                    destination_substring, available
                )
            })?;
            Ok(Self { port, dest, name })
        }
    }

    fn send3(&self, bytes: [u8; 3]) {
        unsafe {
            let mut buffer = AlignedBuffer([0u8; 1024]);
            let list = buffer.0.as_mut_ptr() as *mut c_void;
            let mut packet = MIDIPacketListInit(list);
            if packet.is_null() {
                return;
            }
            packet = MIDIPacketListAdd(
                list,
                buffer.0.len(),
                packet,
                mach_absolute_time(),
                bytes.len(),
                bytes.as_ptr(),
            );
            if packet.is_null() {
                return;
            }
            let status = MIDISend(self.port, self.dest, list as *const c_void);
            if status != 0 {
                eprintln!("MIDI send failed: {}", status);
            }
        }
    }

    fn cc(&self, channel: u8, cc: u8, value: u8) {
        self.send3([0xB0 | (channel & 0x0F), cc & 0x7F, value & 0x7F]);
    }

    /// Send one 14-bit analog value as an MSB + LSB CC pair.
    fn cc14(&self, channel: u8, msb_cc: u8, lsb_cc: u8, value14: u16) {
        let (msb, lsb) = cc14_pair(value14);
        self.cc(channel, msb_cc, msb);
        self.cc(channel, lsb_cc, lsb);
    }
}

#[repr(align(8))]
struct AlignedBuffer([u8; 1024]);

// -- HID runtime -------------------------------------------------------------

struct Shared {
    frame: Mutex<FrameState>,
    dirty: AtomicBool,
    stop: AtomicBool,
    verbose: bool,
    run_loop: AtomicPtr<c_void>,
}

struct HidRuntime {
    shared: &'static Shared,
    midi: Option<MidiOut>,
    channel: u8,
    watch: bool,
    verbose: bool,
    manager: IOHIDManagerRef,
    device: Option<IOHIDDeviceRef>,
    report_buffer: Box<[u8; 256]>,
    prev: InputState,
    initialized: bool,
    down_cc: HashMap<u16, u8>,
    open_options: IOOptionBits,
    knob_values: Analog14,
    fader_values: Analog14,
    pending_knobs: [Option<u16>; 4],
    pending_faders: [Option<u16>; 4],
    last_analog_flush: Instant,
}

impl HidRuntime {
    fn report_event(&self, line: String) {
        if self.watch {
            println!("{}", line);
        } else if self.verbose {
            eprintln!("{}", line);
        }
    }

    fn mark_dirty(&self) {
        if self.watch {
            // Watch mode is pure observation: it never schedules or writes
            // output frames (including attach/detach/input resends).
            return;
        }
        self.shared.dirty.store(true, Ordering::SeqCst);
    }

    fn handle_input_report(&mut self, report_id: u32, data: &[u8]) {
        let full = with_id(report_id as u8, data);
        let state = match decode_input(&full) {
            Some(state) => state,
            None => return,
        };
        if self.initialized && state == self.prev {
            // Some devices repeat input reports while idle; only schedule an
            // output resend when actual control state changed.
            return;
        }
        let was_initialized = self.initialized;
        self.mark_dirty();
        if !was_initialized {
            // First report after attach: adopt current analog/encoder
            // positions without emitting events.
            for index in 0..4 {
                self.knob_values.prime(index, state.knobs[index]);
                self.fader_values.prime(index, state.faders[index]);
            }
        }
        for index in 0..16 {
            let was = pad_bit(self.prev.pads, index);
            let now = pad_bit(state.pads, index);
            if was == now {
                continue;
            }
            let key = index as u16;
            let cc = pad_cc(index);
            if now {
                self.down_cc.insert(key, cc);
                self.report_event(format!("pad {} down cc {}", index, cc));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, cc, 127);
                }
            } else if self.down_cc.remove(&key).is_some() {
                self.report_event(format!("pad {} up cc {}", index, cc));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, cc, 0);
                }
            }
        }
        for &(flag, name, cc) in BUTTON_MAP.iter() {
            let was = self.prev.buttons & flag != 0;
            let now = state.buttons & flag != 0;
            if was == now {
                continue;
            }
            let key = 16 + cc as u16;
            if now {
                self.down_cc.insert(key, cc);
                self.report_event(format!("btn {} down cc {}", name, cc));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, cc, 127);
                }
            } else if self.down_cc.remove(&key).is_some() {
                self.report_event(format!("btn {} up cc {}", name, cc));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, cc, 0);
                }
            }
        }
        for index in 0..4 {
            if let Some(value14) = self.knob_values.update(index, state.knobs[index]) {
                let (msb, lsb) = (knob_msb_cc(index), knob_lsb_cc(index));
                self.report_event(format!(
                    "knob {} raw {} -> 14-bit {} (cc {} {} / cc {} {})",
                    index, state.knobs[index], value14, msb, cc14_pair(value14).0, lsb,
                    cc14_pair(value14).1
                ));
                if self.midi.is_some() {
                    self.pending_knobs[index] = Some(value14);
                }
            }
            if let Some(value14) = self.fader_values.update(index, state.faders[index]) {
                let (msb, lsb) = (fader_msb_cc(index), fader_lsb_cc(index));
                self.report_event(format!(
                    "fader {} raw {} -> 14-bit {} (cc {} {} / cc {} {})",
                    index, state.faders[index], value14, msb, cc14_pair(value14).0, lsb,
                    cc14_pair(value14).1
                ));
                if self.midi.is_some() {
                    self.pending_faders[index] = Some(value14);
                }
            }
        }
        if was_initialized && self.prev.encoder != state.encoder {
            let delta = encoder_delta(self.prev.encoder, state.encoder);
            if delta != 0 {
                let relative = encoder_relative_cc(delta);
                self.report_event(format!(
                    "encoder {:+} (counter {}, cc {} value {})",
                    delta, state.encoder, ENCODER_TURN_CC, relative
                ));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, ENCODER_TURN_CC, relative);
                }
            }
        }
        self.prev = state;
        self.initialized = true;
    }

    fn release_held(&mut self) {
        for (_key, cc) in self.down_cc.drain() {
            if let Some(midi) = &self.midi {
                midi.cc(self.channel, cc, 0);
            }
        }
    }

    fn has_pending_analog(&self) -> bool {
        self.pending_knobs.iter().any(|value| value.is_some())
            || self.pending_faders.iter().any(|value| value.is_some())
    }

    fn analog_wait(&self, now: Instant) -> Duration {
        if !self.has_pending_analog() {
            return MAX_LOOP_WAIT;
        }
        ANALOG_MIDI_INTERVAL
            .saturating_sub(now.duration_since(self.last_analog_flush))
    }

    fn flush_pending_analog(&mut self, now: Instant, force: bool) {
        if !self.has_pending_analog() {
            return;
        }
        if !force
            && now.duration_since(self.last_analog_flush) < ANALOG_MIDI_INTERVAL
        {
            return;
        }
        if let Some(midi) = &self.midi {
            for index in 0..4 {
                if let Some(value14) = self.pending_knobs[index].take() {
                    midi.cc14(
                        self.channel,
                        knob_msb_cc(index),
                        knob_lsb_cc(index),
                        value14,
                    );
                }
                if let Some(value14) = self.pending_faders[index].take() {
                    midi.cc14(
                        self.channel,
                        fader_msb_cc(index),
                        fader_lsb_cc(index),
                        value14,
                    );
                }
            }
        } else {
            self.pending_knobs = [None; 4];
            self.pending_faders = [None; 4];
        }
        self.last_analog_flush = now;
    }

    fn attach(&mut self, device: IOHIDDeviceRef) {
        if self.device.is_some() {
            return;
        }
        let serial = unsafe { get_string_property(device, "SerialNumber").unwrap_or_default() };
        let result = unsafe { IOHIDDeviceOpen(device, self.open_options) };
        if result != IO_RETURN_SUCCESS {
            eprintln!(
                "F1 HID open failed: {} (try --seize, close Controller Editor, disable NIHardwareAgent)",
                result
            );
            return;
        }
        unsafe {
            IOHIDDeviceRegisterInputReportCallback(
                device,
                self.report_buffer.as_mut_ptr(),
                self.report_buffer.len() as CFIndex,
                input_report_callback,
                self as *mut HidRuntime as *mut c_void,
            );
        }
        self.device = Some(device);
        self.prev = InputState::default();
        self.initialized = false;
        self.knob_values = Analog14::new();
        self.fader_values = Analog14::new();
        self.pending_knobs = [None; 4];
        self.pending_faders = [None; 4];
        self.last_analog_flush = Instant::now() - ANALOG_MIDI_INTERVAL;
        self.down_cc.clear();
        self.mark_dirty();
        if self.verbose {
            eprintln!("attached F1 {}", serial);
        }
    }

    fn detach(&mut self, device: IOHIDDeviceRef) {
        if self.device != Some(device) {
            return;
        }
        self.release_held();
        self.device = None;
        self.prev = InputState::default();
        self.initialized = false;
        self.mark_dirty();
        if self.verbose {
            eprintln!("detached F1; released held CCs");
        }
    }
}

extern "C" fn device_matching_callback(
    context: *mut c_void,
    _result: IOReturn,
    _sender: *mut c_void,
    device: IOHIDDeviceRef,
) {
    if context.is_null() || device.is_null() {
        return;
    }
    let runtime = unsafe { &mut *(context as *mut HidRuntime) };
    runtime.attach(device);
}

extern "C" fn device_removal_callback(
    context: *mut c_void,
    _result: IOReturn,
    _sender: *mut c_void,
    device: IOHIDDeviceRef,
) {
    if context.is_null() || device.is_null() {
        return;
    }
    let runtime = unsafe { &mut *(context as *mut HidRuntime) };
    runtime.detach(device);
}

extern "C" fn input_report_callback(
    context: *mut c_void,
    _result: IOReturn,
    _sender: *mut c_void,
    report_type: u32,
    report_id: u32,
    report: *mut u8,
    report_length: CFIndex,
) {
    if context.is_null() || report.is_null() || report_length <= 0 {
        return;
    }
    if report_type != IO_HID_REPORT_TYPE_INPUT {
        return;
    }
    let runtime = unsafe { &mut *(context as *mut HidRuntime) };
    let data = unsafe { std::slice::from_raw_parts(report, report_length as usize) };
    runtime.handle_input_report(report_id, data);
}

unsafe fn cf_string(s: &str) -> CFStringRef {
    let c = CString::new(s).expect("string with nul byte");
    CFStringCreateWithCString(std::ptr::null(), c.as_ptr(), KCF_UTF8)
}

unsafe fn cf_number_i32(value: i32) -> CFNumberRef {
    CFNumberCreate(
        std::ptr::null(),
        KCF_NUMBER_SINT32,
        &value as *const i32 as *const c_void,
    )
}

unsafe fn cf_string_to_string(s: CFStringRef) -> String {
    if s.is_null() {
        return String::new();
    }
    let mut buffer = [0i8; 256];
    if CFStringGetCString(s, buffer.as_mut_ptr(), buffer.len() as CFIndex, KCF_UTF8) == 0 {
        return String::new();
    }
    CStr::from_ptr(buffer.as_ptr())
        .to_string_lossy()
        .into_owned()
}

unsafe fn get_string_property(device: IOHIDDeviceRef, key: &str) -> Option<String> {
    let cf_key = cf_string(key);
    let value = IOHIDDeviceGetProperty(device, cf_key);
    if value.is_null() || CFGetTypeID(value) != CFStringGetTypeID() {
        return None;
    }
    Some(cf_string_to_string(value as CFStringRef))
}

unsafe fn get_int_property(device: IOHIDDeviceRef, key: &str) -> Option<i32> {
    let cf_key = cf_string(key);
    let value = IOHIDDeviceGetProperty(device, cf_key);
    if value.is_null() || CFGetTypeID(value) != CFNumberGetTypeID() {
        return None;
    }
    let mut out = 0i32;
    if CFNumberGetValue(
        value as CFNumberRef,
        KCF_NUMBER_SINT32,
        &mut out as *mut i32 as *mut c_void,
    ) != 0
    {
        Some(out)
    } else {
        None
    }
}

struct FoundDevice {
    device: IOHIDDeviceRef,
    serial: String,
    product: String,
    usage_page: i32,
    usage: i32,
}

unsafe fn find_f1_devices() -> Result<Vec<FoundDevice>, String> {
    let manager = IOHIDManagerCreate(std::ptr::null(), 0);
    if manager.is_null() {
        return Err("IOHIDManagerCreate failed".to_string());
    }
    let key_vendor = cf_string("VendorID");
    let key_product = cf_string("ProductID");
    let val_vendor = cf_number_i32(VENDOR_ID);
    let val_product = cf_number_i32(PRODUCT_ID);
    let keys = [key_vendor as *const c_void, key_product as *const c_void];
    let values = [val_vendor as *const c_void, val_product as *const c_void];
    let dict = CFDictionaryCreate(
        std::ptr::null(),
        keys.as_ptr(),
        values.as_ptr(),
        2,
        &kCFTypeDictionaryKeyCallBacks as *const u8 as *const c_void,
        &kCFTypeDictionaryValueCallBacks as *const u8 as *const c_void,
    );
    IOHIDManagerSetDeviceMatching(manager, dict);
    let open_result = IOHIDManagerOpen(manager, 0);
    if open_result != IO_RETURN_SUCCESS {
        return Err(format!("IOHIDManagerOpen failed: {}", open_result));
    }
    let set = IOHIDManagerCopyDevices(manager);
    if set.is_null() {
        return Ok(Vec::new());
    }
    let count = CFSetGetCount(set);
    if count <= 0 {
        CFRelease(set);
        return Ok(Vec::new());
    }
    let mut pointers = vec![std::ptr::null::<c_void>(); count as usize];
    CFSetGetValues(set, pointers.as_mut_ptr());
    CFRelease(set);
    let mut devices = Vec::new();
    for pointer in pointers {
        if pointer.is_null() {
            continue;
        }
        let device = pointer as IOHIDDeviceRef;
        devices.push(FoundDevice {
            device,
            serial: get_string_property(device, "SerialNumber").unwrap_or_default(),
            product: get_string_property(device, "Product").unwrap_or_default(),
            usage_page: get_int_property(device, "PrimaryUsagePage").unwrap_or(0),
            usage: get_int_property(device, "PrimaryUsage").unwrap_or(0),
        });
    }
    Ok(devices)
}

fn pick_device(mut devices: Vec<FoundDevice>) -> Option<FoundDevice> {
    if let Some(position) = devices.iter().position(|d| d.usage_page == 0xFF01) {
        Some(devices.swap_remove(position))
    } else {
        devices.into_iter().next()
    }
}

fn write_report(device: IOHIDDeviceRef, bytes: &[u8; OUTPUT_REPORT_LEN]) -> Result<(), String> {
    let result = unsafe {
        IOHIDDeviceSetReport(
            device,
            IO_HID_REPORT_TYPE_OUTPUT,
            OUTPUT_REPORT_ID as CFIndex,
            bytes.as_ptr(),
            OUTPUT_REPORT_LEN as CFIndex,
        )
    };
    if result == IO_RETURN_SUCCESS {
        Ok(())
    } else {
        Err(format!("IOHIDDeviceSetReport failed: {}", result))
    }
}

// -- CLI ------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Mode {
    List,
    TestLights,
    Watch,
    Bridge,
    Help,
}

struct Options {
    mode: Mode,
    seize: bool,
    midi_dest: Option<String>,
    channel: u8,
    verbose: bool,
    fps: u32,
    interval_ms: u64,
}

fn set_mode(slot: &mut Option<Mode>, mode: Mode) -> Result<(), String> {
    if slot.is_some() {
        return Err(
            "choose one mode: --list, --test-lights, --watch, or --bridge".to_string(),
        );
    }
    *slot = Some(mode);
    Ok(())
}

fn take_value(iter: &mut impl Iterator<Item = String>, flag: &str) -> Result<String, String> {
    iter.next()
        .ok_or_else(|| format!("{} requires a value", flag))
}

fn parse_args() -> Result<Options, String> {
    let mut mode: Option<Mode> = None;
    let mut options = Options {
        mode: Mode::Bridge,
        seize: false,
        midi_dest: None,
        channel: DEFAULT_CHANNEL,
        verbose: false,
        fps: DEFAULT_FPS,
        interval_ms: 600,
    };
    let mut iter = std::env::args().skip(1);
    while let Some(arg) = iter.next() {
        match arg.as_str() {
            "--list" => set_mode(&mut mode, Mode::List)?,
            "--test-lights" => set_mode(&mut mode, Mode::TestLights)?,
            "--watch" => set_mode(&mut mode, Mode::Watch)?,
            "--bridge" => set_mode(&mut mode, Mode::Bridge)?,
            "--help" | "-h" => set_mode(&mut mode, Mode::Help)?,
            "--seize" => options.seize = true,
            "--verbose" | "-v" => options.verbose = true,
            "--midi" => options.midi_dest = Some(take_value(&mut iter, "--midi")?),
            "--channel" => {
                let raw = take_value(&mut iter, "--channel")?;
                let value: i32 = raw
                    .parse()
                    .map_err(|_| format!("invalid --channel: {}", raw))?;
                if !(0..=15).contains(&value) {
                    return Err(format!("--channel out of range 0..15: {}", raw));
                }
                options.channel = value as u8;
            }
            "--fps" => {
                let raw = take_value(&mut iter, "--fps")?;
                let value: u32 = raw
                    .parse()
                    .map_err(|_| format!("invalid --fps: {}", raw))?;
                if !(1..=MAX_FPS).contains(&value) {
                    return Err(format!("--fps out of range 1..{}: {}", MAX_FPS, raw));
                }
                options.fps = value;
            }
            "--interval-ms" => {
                let raw = take_value(&mut iter, "--interval-ms")?;
                options.interval_ms = raw
                    .parse()
                    .map_err(|_| format!("invalid --interval-ms: {}", raw))?;
            }
            other => return Err(format!("unknown argument: {}", other)),
        }
    }
    let mode = mode.unwrap_or(Mode::Bridge);
    if mode == Mode::Watch && options.midi_dest.is_some() {
        return Err("--watch does not send MIDI; use bridge mode".to_string());
    }
    options.mode = mode;
    Ok(options)
}

fn frame_interval(fps: u32) -> Duration {
    Duration::from_millis((1000 / fps.max(1)) as u64)
}

fn install_signal_handlers() {
    extern "C" fn handle_signal(_sig: i32) {
        SIGNAL_STOP.store(true, Ordering::SeqCst);
    }
    unsafe {
        signal(2, handle_signal as *const () as usize);
        signal(15, handle_signal as *const () as usize);
    }
}

fn should_stop(shared: &Shared) -> bool {
    SIGNAL_STOP.load(Ordering::SeqCst) || shared.stop.load(Ordering::SeqCst)
}

fn wake_run_loop(shared: &Shared) {
    let run_loop = shared.run_loop.load(Ordering::SeqCst);
    if !run_loop.is_null() {
        unsafe {
            CFRunLoopWakeUp(run_loop);
        }
    }
}

/// Wait before the next frame/keepalive deadline, capped for exit latency.
fn loop_wait(dirty: bool, since_last_write: Duration, frame_interval: Duration) -> Duration {
    let target = if dirty {
        frame_interval
    } else {
        KEEPALIVE_INTERVAL
    };
    target
        .saturating_sub(since_last_write)
        .min(MAX_LOOP_WAIT)
}

/// Only bridge mode writes HID output frames; watch mode is pure observation.
fn mode_writes_frames(mode: Mode) -> bool {
    mode == Mode::Bridge
}

/// Whether the output loop should write a frame: never in watch mode,
/// otherwise on a dirty frame deadline or the 1 s keepalive deadline.
fn should_write_frame(
    watch: bool,
    dirty: bool,
    since_last_write: Duration,
    frame_interval: Duration,
) -> bool {
    if watch {
        return false;
    }
    let due = dirty && since_last_write >= frame_interval;
    let keepalive = since_last_write >= KEEPALIVE_INTERVAL;
    due || keepalive
}

fn sleep_interruptible(ms: u64) {
    let deadline = Instant::now() + Duration::from_millis(ms);
    while Instant::now() < deadline {
        if SIGNAL_STOP.load(Ordering::SeqCst) {
            return;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

fn test_light_steps() -> Vec<(String, [u8; OUTPUT_REPORT_LEN])> {
    let mut steps: Vec<(String, [u8; OUTPUT_REPORT_LEN])> = Vec::new();

    // All display segments on (both digit masks 127 with dots).
    let mut frame = FrameState::new();
    frame.set_display_masks(127, 127, true, true, 127);
    steps.push(("all display segments on".to_string(), frame.bytes));

    // Glyph pair L / r (masks: L = d+e+f = 112, r = e+g = 33).
    let mut frame = FrameState::new();
    frame.set_display_masks(112, 33, false, false, 127);
    steps.push(("display glyphs L / r".to_string(), frame.bytes));

    for (label, (r, g, b)) in [
        ("pads red", (127u8, 0u8, 0u8)),
        ("pads green", (0, 127, 0)),
        ("pads blue", (0, 0, 127)),
        ("pads white", (127, 127, 127)),
    ] {
        let mut frame = FrameState::new();
        for index in 0..16 {
            frame.set_pad(index, r, g, b);
        }
        steps.push((label.to_string(), frame.bytes));
    }

    let mut frame = FrameState::new();
    frame.set_pad(0, 127, 0, 0);
    frame.set_pad(3, 0, 127, 0);
    frame.set_pad(12, 0, 0, 127);
    frame.set_pad(15, 127, 127, 127);
    steps.push((
        "pad corners: top-left red, top-right green, bottom-left blue, bottom-right white"
            .to_string(),
        frame.bytes,
    ));

    let mut frame = FrameState::new();
    for offset in 17..=24 {
        frame.set_led(offset, 127);
    }
    steps.push(("top buttons on".to_string(), frame.bytes));

    let mut frame = FrameState::new();
    for index in 0..4 {
        frame.set_bottom(index, 127, 0);
    }
    steps.push(("bottom buttons LED a only".to_string(), frame.bytes));

    let mut frame = FrameState::new();
    for index in 0..4 {
        frame.set_bottom(index, 0, 127);
    }
    steps.push(("bottom buttons LED b only".to_string(), frame.bytes));

    steps.push(("all off".to_string(), FrameState::new().bytes));
    steps
}

fn run_test_lights(device: IOHIDDeviceRef, serial: &str, interval_ms: u64) -> Result<(), String> {
    println!("F1 {} test lights", serial);
    let steps = test_light_steps();
    for (index, (label, bytes)) in steps.iter().enumerate() {
        if SIGNAL_STOP.load(Ordering::SeqCst) {
            break;
        }
        println!("[{}/{}] {}", index + 1, steps.len(), label);
        write_report(device, bytes)?;
        sleep_interruptible(interval_ms);
    }
    write_report(device, &FrameState::new().bytes)?;
    println!("done");
    Ok(())
}

unsafe fn setup_manager(runtime_ptr: *mut HidRuntime) -> Result<(), String> {
    let runtime = &mut *runtime_ptr;
    let manager = IOHIDManagerCreate(std::ptr::null(), 0);
    if manager.is_null() {
        return Err("IOHIDManagerCreate failed".to_string());
    }
    runtime.manager = manager;
    let key_vendor = cf_string("VendorID");
    let key_product = cf_string("ProductID");
    let val_vendor = cf_number_i32(VENDOR_ID);
    let val_product = cf_number_i32(PRODUCT_ID);
    let keys = [key_vendor as *const c_void, key_product as *const c_void];
    let values = [val_vendor as *const c_void, val_product as *const c_void];
    let dict = CFDictionaryCreate(
        std::ptr::null(),
        keys.as_ptr(),
        values.as_ptr(),
        2,
        &kCFTypeDictionaryKeyCallBacks as *const u8 as *const c_void,
        &kCFTypeDictionaryValueCallBacks as *const u8 as *const c_void,
    );
    IOHIDManagerSetDeviceMatching(manager, dict);
    IOHIDManagerRegisterDeviceMatchingCallback(
        manager,
        device_matching_callback,
        runtime_ptr as *mut c_void,
    );
    IOHIDManagerRegisterDeviceRemovalCallback(
        manager,
        device_removal_callback,
        runtime_ptr as *mut c_void,
    );
    IOHIDManagerScheduleWithRunLoop(manager, CFRunLoopGetCurrent(), kCFRunLoopDefaultMode);
    let open_result = IOHIDManagerOpen(manager, 0);
    if open_result != IO_RETURN_SUCCESS {
        return Err(format!("IOHIDManagerOpen failed: {}", open_result));
    }
    Ok(())
}

fn pulse_status(shared: &Shared, now: Instant) -> (bool, Option<Duration>) {
    match shared.frame.lock() {
        Ok(frame) => (
            frame
                .pulses
                .iter()
                .any(|pulse| pulse.start <= now && now < pulse.end),
            frame.next_pulse_wait(now),
        ),
        Err(_) => (false, None),
    }
}

fn spawn_stdin_thread(shared: &'static Shared) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let stdin = io::stdin();
        let mut reader = stdin.lock();
        let mut line = String::new();
        loop {
            line.clear();
            match reader.read_line(&mut line) {
                Ok(0) => {
                    // stdin closed (Live quit): stop and clear lights.
                    shared.stop.store(true, Ordering::SeqCst);
                    wake_run_loop(shared);
                    break;
                }
                Ok(_) => {
                    let trimmed = line.trim();
                    if trimmed.is_empty() {
                        continue;
                    }
                    match parse_command(trimmed) {
                        Ok(Command::Ping) => {
                            println!("PONG");
                            let _ = io::stdout().flush();
                        }
                        Ok(Command::Quit) => {
                            shared.stop.store(true, Ordering::SeqCst);
                            wake_run_loop(shared);
                            break;
                        }
                        Ok(command) => {
                            let result = match shared.frame.lock() {
                                Ok(mut frame) => apply_command(&mut frame, &command),
                                Err(_) => Ok(()),
                            };
                            match result {
                                Ok(()) => {
                                    shared.dirty.store(true, Ordering::SeqCst);
                                    wake_run_loop(shared);
                                    if shared.verbose {
                                        eprintln!("ok {}", trimmed);
                                    }
                                }
                                Err(error) => eprintln!("ERROR {}", error),
                            }
                        }
                        Err(error) => eprintln!("ERROR {}", error),
                    }
                }
                Err(error) => {
                    eprintln!("stdin error: {}", error);
                    shared.stop.store(true, Ordering::SeqCst);
                    wake_run_loop(shared);
                    break;
                }
            }
        }
    })
}

fn run_hid(options: Options) -> Result<(), String> {
    let bridge = options.mode == Mode::Bridge;
    let watch = options.mode == Mode::Watch;
    let midi = if bridge {
        let destination = options
            .midi_dest
            .as_deref()
            .unwrap_or(DEFAULT_MIDI_DESTINATION);
        Some(MidiOut::new(destination)?)
    } else {
        None
    };
    let shared: &'static Shared = Box::leak(Box::new(Shared {
        frame: Mutex::new(FrameState::new()),
        dirty: AtomicBool::new(!watch),
        stop: AtomicBool::new(false),
        verbose: options.verbose,
        run_loop: AtomicPtr::new(std::ptr::null_mut()),
    }));
    let mut runtime = HidRuntime {
        shared,
        midi,
        channel: options.channel,
        watch,
        verbose: options.verbose,
        manager: std::ptr::null_mut(),
        device: None,
        report_buffer: Box::new([0u8; 256]),
        prev: InputState::default(),
        initialized: false,
        down_cc: HashMap::new(),
        open_options: if options.seize { IO_HID_OPTIONS_SEIZE } else { 0 },
        knob_values: Analog14::new(),
        fader_values: Analog14::new(),
        pending_knobs: [None; 4],
        pending_faders: [None; 4],
        last_analog_flush: Instant::now() - ANALOG_MIDI_INTERVAL,
    };
    let runtime_ptr = &mut runtime as *mut HidRuntime;
    unsafe {
        setup_manager(runtime_ptr)?;
        shared.run_loop.store(CFRunLoopGetCurrent(), Ordering::SeqCst);
    }
    if bridge {
        let midi_name = runtime
            .midi
            .as_ref()
            .map(|m| m.name.clone())
            .unwrap_or_else(|| "none".to_string());
        println!("READY midi={}", midi_name);
        let _ = io::stdout().flush();
        let _stdin_thread = spawn_stdin_thread(shared);
    } else {
        eprintln!("watching F1 HID input (Ctrl-C to stop); no MIDI is sent");
    }
    let frame_interval = frame_interval(options.fps);
    let mut last_write = Instant::now() - Duration::from_secs(2);
    let mut last_pulse_active = false;
    let mut last_pulse_mask = 0u16;
    let mut last_led_mask = 0u8;
    let mut last_button_mask = 0u8;
    while !should_stop(shared) {
        let now = Instant::now();
        let dirty = shared.dirty.load(Ordering::SeqCst);
        let (active_pulse, pulse_wait) = pulse_status(shared, now);
        let effective_dirty = dirty || active_pulse || last_pulse_active;
        let frame_wait = if mode_writes_frames(options.mode) {
            loop_wait(
                effective_dirty,
                now.duration_since(last_write),
                frame_interval,
            )
        } else {
            // Watch mode never writes frames, so there is no frame
            // deadline to wait for; keep the loop responsive to signals.
            MAX_LOOP_WAIT
        };
        let mut wait = std::cmp::min(frame_wait, runtime.analog_wait(now));
        if let Some(pulse_delay) = pulse_wait {
            wait = std::cmp::min(wait, pulse_delay);
        }
        unsafe {
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, wait.as_secs_f64(), 0);
        }
        let now = Instant::now();
        runtime.flush_pending_analog(now, false);
        let mut frame_to_write = None;
        if let Ok(mut frame) = shared.frame.lock() {
            let active_pulse = frame.refresh_pulses(now);
            let pulse_mask = frame.pulse_mask(now);
            let led_mask = frame.led_mask(now);
            let button_mask = frame.button_mask(now);
            let pulse_edge = pulse_mask != last_pulse_mask
                || led_mask != last_led_mask
                || button_mask != last_button_mask;
            let dirty_now = shared.dirty.load(Ordering::SeqCst);
            let effective_dirty = dirty_now || active_pulse || last_pulse_active;
            let frame_due = should_write_frame(
                watch,
                effective_dirty,
                now.duration_since(last_write),
                frame_interval,
            );
            // Pulse start/end edges are visual note events; write them
            // immediately instead of waiting for the next 60 Hz frame slot.
            if !watch && (pulse_edge || frame_due) {
                frame_to_write = Some(frame.output_bytes(now));
                shared.dirty.store(false, Ordering::SeqCst);
            }
            last_pulse_active = active_pulse;
            last_pulse_mask = pulse_mask;
            last_led_mask = led_mask;
            last_button_mask = button_mask;
        }
        if let Some(bytes) = frame_to_write {
            if let Some(device) = runtime.device {
                if let Err(error) = write_report(device, &bytes) {
                    if options.verbose {
                        eprintln!("write error: {}", error);
                    }
                }
                last_write = now;
            }
        }
    }
    runtime.release_held();
    if mode_writes_frames(options.mode) {
        if let Some(device) = runtime.device {
            // Clear all lights on exit (quit/stdin close/signal).
            let _ = write_report(device, &FrameState::new().bytes);
        }
    }
    Ok(())
}

fn print_help() {
    println!(
        "f1-hid-helper: dumb HID bridge for F1HidMain\n\
         \n\
         modes:\n\
         \x20 (bridge)                 read frame commands on stdin, send inputs as MIDI (default)\n\
         \x20 --watch                 print decoded controls to stdout (no MIDI)\n\
         \x20 --test-lights           cycle pads, display segments and button LEDs\n\
         \x20 --list                  list matching F1 HID interfaces\n\
         \n\
         options:\n\
         \x20 --seize                 open the HID device exclusively\n\
         \x20 --midi <substring>      CoreMIDI destination (default {:?})\n\
         \x20 --channel <0-15>        MIDI channel (default {})\n\
         \x20 --fps <1-{}>            output frame rate (default {}; use 30 if 60 flickers)\n\
         \x20 --interval-ms <ms>      delay between --test-lights steps (default 600)\n\
         \x20 --verbose, -v           log events and commands to stderr\n\
         \x20 --help, -h              this help\n\
         \n\
         bridge mode prints 'READY midi=<destination>' on stdout, then reads\n\
         stdin commands (one per line):\n\
         \x20 pad <0-15> <r> <g> <b>\n\
         \x20 btn <browse|size|type|reverse|shift|capture|quant|sync|s1..s4> <0-127>\n\
         \x20 bottom <1-4> <led_a> <led_b>\n\
         \x20 disp <left_mask> <right_mask> <left_dot> <right_dot> <brightness>\n\
         \x20 raw <1-80> <0-127>\n\
         \x20 clear | resend | ping | quit\n\
         \n\
         disp masks are 7-bit segment bitmasks with bit order\n\
         \x20 g=1<<0, c=1<<1, b=1<<2, a=1<<3, f=1<<4, e=1<<5, d=1<<6;\n\
         \x20 dots are 0 or 1. Lights are cleared on quit, stdin close and\n\
         \x20 SIGINT/SIGTERM; held CCs are released when the F1 is removed.",
        DEFAULT_MIDI_DESTINATION, DEFAULT_CHANNEL, MAX_FPS, DEFAULT_FPS
    );
}

fn real_main() -> Result<i32, String> {
    let options = parse_args()?;
    if options.mode == Mode::Help {
        print_help();
        return Ok(0);
    }
    install_signal_handlers();
    if !unsafe { IOHIDRequestAccess(IO_HID_REQUEST_TYPE_LISTEN_EVENT) } {
        eprintln!(
            "warning: Input Monitoring is not granted. Grant it in System Settings > Privacy & Security > Input Monitoring."
        );
    }
    if matches!(options.mode, Mode::List | Mode::TestLights) {
        let devices = unsafe { find_f1_devices()? };
        if options.mode == Mode::List {
            if devices.is_empty() {
                println!(
                    "no Kontrol F1 HID device found (VID 0x{:04X}, PID 0x{:04X})",
                    VENDOR_ID, PRODUCT_ID
                );
                return Ok(1);
            }
            for (index, found) in devices.iter().enumerate() {
                println!(
                    "{}: serial={} product={} usage_page=0x{:X} usage=0x{:X}",
                    index, found.serial, found.product, found.usage_page, found.usage
                );
            }
            return Ok(0);
        }
        let found = pick_device(devices).ok_or_else(|| {
            "no Kontrol F1 HID device found (VID 0x17CC, PID 0x1120)".to_string()
        })?;
        let options_bits = if options.seize { IO_HID_OPTIONS_SEIZE } else { 0 };
        let open_result = unsafe { IOHIDDeviceOpen(found.device, options_bits) };
        if open_result != IO_RETURN_SUCCESS {
            return Err(format!(
                "IOHIDDeviceOpen failed ({}). Close Controller Editor/Traktor, disable NIHardwareAgent, or try --seize.",
                open_result
            ));
        }
        run_test_lights(found.device, &found.serial, options.interval_ms)?;
        return Ok(0);
    }
    run_hid(options)?;
    Ok(0)
}

fn main() {
    match real_main() {
        Ok(code) => std::process::exit(code),
        Err(error) => {
            eprintln!("error: {}", error);
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decodes_input_report() {
        let mut report = [0u8; 22];
        report[0] = 0x01;
        report[1] = 0x80;
        report[2] = 0x01;
        report[3] = 0x80 | 0x04;
        report[4] = 0x80 | 0x08 | 0x02;
        report[5] = 200;
        report[6] = 0xFF;
        report[7] = 0x0F;
        report[14] = 0x00;
        report[15] = 0x08;
        let state = decode_input(&report).expect("valid report");
        assert!(pad_bit(state.pads, 0));
        assert!(pad_bit(state.pads, 15));
        assert!(!pad_bit(state.pads, 1));
        assert!(state.buttons & BTN_SHIFT != 0);
        assert!(state.buttons & BTN_ENCODER_PUSH != 0);
        assert!(state.buttons & BTN_BOTTOM1 != 0);
        assert!(state.buttons & BTN_SYNC != 0);
        assert!(state.buttons & BTN_CAPTURE != 0);
        assert!(state.buttons & BTN_QUANT == 0);
        assert_eq!(state.encoder, 200);
        assert_eq!(state.knobs[0], 4095);
        assert_eq!(state.faders[0], 2048);
    }

    #[test]
    fn rejects_bad_input_reports() {
        assert!(decode_input(&[0x01, 0x00]).is_none());
        let mut report = [0u8; 22];
        report[0] = 0x02;
        assert!(decode_input(&report).is_none());
    }

    #[test]
    fn report_with_id_normalizes_short_buffer() {
        let raw = [0u8; 21];
        let full = with_id(0x01, &raw);
        assert_eq!(full.len(), 22);
        assert_eq!(full[0], 0x01);
        assert!(decode_input(&full).is_some());
        let mut with_report_id = [0u8; 22];
        with_report_id[0] = 0x01;
        assert_eq!(with_id(0x01, &with_report_id).len(), 22);
    }

    #[test]
    fn encoder_delta_wraps_and_clamps() {
        assert_eq!(encoder_delta(250, 2), 8);
        assert_eq!(encoder_delta(2, 250), -8);
        assert_eq!(encoder_delta(10, 10), 0);
        assert_eq!(encoder_delta(0, 100), 63);
        assert_eq!(encoder_delta(0, 200), -56);
    }

    #[test]
    fn encoder_relative_cc_matches_twos_complement() {
        assert_eq!(encoder_relative_cc(0), 0);
        assert_eq!(encoder_relative_cc(1), 1);
        assert_eq!(encoder_relative_cc(63), 63);
        assert_eq!(encoder_relative_cc(-1), 127);
        assert_eq!(encoder_relative_cc(-63), 65);
    }

    #[test]
    fn scales_12_bit_to_14_bit() {
        assert_eq!(scale14(0), 0);
        assert_eq!(scale14(1), 4);
        assert_eq!(scale14(2048), 8192);
        assert_eq!(scale14(4095), 16380);
        assert_eq!(scale14(0xFFF0), 16320); // masked to 12 bits (0xFF0)
    }

    #[test]
    fn splits_14_bit_value_into_msb_and_lsb() {
        assert_eq!(cc14_pair(0), (0, 0));
        assert_eq!(cc14_pair(8192), (64, 0));
        assert_eq!(cc14_pair(16383), (127, 127));
        assert_eq!(cc14_pair(16380), (127, 124));
    }

    #[test]
    fn analog14_emits_only_on_change() {
        let mut analog = Analog14::new();
        assert_eq!(analog.update(0, 0), Some(0));
        assert_eq!(analog.update(0, 0), None);
        assert_eq!(analog.update(0, 4095), Some(16380));
        // Priming adopts the current position without emitting.
        analog.prime(1, 2048);
        assert_eq!(analog.update(1, 2048), None);
        assert_eq!(analog.update(1, 2049), Some(8196));
        assert_eq!(analog.update(4, 100), None);
    }

    #[test]
    fn maps_controls_to_fixed_ccs() {
        assert_eq!(pad_cc(0), 20);
        assert_eq!(pad_cc(15), 35);
        // Named buttons map to their fixed CCs (sync 40 ... shift 47,
        // s1-s4 48-51, encoder push 52).
        let named: std::collections::HashMap<&str, u8> = BUTTON_MAP
            .iter()
            .map(|&(_, name, cc)| (name, cc))
            .collect();
        assert_eq!(named["sync"], 40);
        assert_eq!(named["shift"], 47);
        assert_eq!(named["s1"], 48);
        assert_eq!(named["s4"], 51);
        assert_eq!(named["encoder_push"], 52);
        assert_eq!(named.len(), 13);
        assert_eq!(knob_msb_cc(0), 70);
        assert_eq!(knob_msb_cc(3), 73);
        assert_eq!(knob_lsb_cc(0), 86);
        assert_eq!(knob_lsb_cc(3), 89);
        assert_eq!(fader_msb_cc(0), 74);
        assert_eq!(fader_msb_cc(3), 77);
        assert_eq!(fader_lsb_cc(0), 90);
        assert_eq!(fader_lsb_cc(3), 93);
        assert_eq!(ENCODER_TURN_CC, 60);
        // Every mapped CC is unique.
        let mut ccs: Vec<u8> = (0..16).map(pad_cc).collect();
        ccs.extend(BUTTON_MAP.iter().map(|&(_, _, cc)| cc));
        ccs.push(ENCODER_TURN_CC);
        ccs.extend((0..4).map(knob_msb_cc));
        ccs.extend((0..4).map(knob_lsb_cc));
        ccs.extend((0..4).map(fader_msb_cc));
        ccs.extend((0..4).map(fader_lsb_cc));
        ccs.sort();
        ccs.dedup();
        assert_eq!(ccs.len(), 16 + BUTTON_MAP.len() + 1 + 16);
    }

    #[test]
    fn parses_and_applies_frame_commands() {
        let mut frame = FrameState::new();
        apply_command(&mut frame, &parse_command("pad 0 1 2 3").unwrap()).unwrap();
        // Pads are stored blue, red, green.
        assert_eq!(frame.bytes[25], 3);
        assert_eq!(frame.bytes[26], 1);
        assert_eq!(frame.bytes[27], 2);
        apply_command(&mut frame, &parse_command("btn shift 90").unwrap()).unwrap();
        assert_eq!(frame.bytes[21], 90);
        apply_command(&mut frame, &parse_command("btn s2 40").unwrap()).unwrap();
        assert_eq!(frame.bytes[77], 40);
        assert_eq!(frame.bytes[78], 40);
        apply_command(&mut frame, &parse_command("bottom 1 10 20").unwrap()).unwrap();
        assert_eq!(frame.bytes[79], 10);
        assert_eq!(frame.bytes[80], 20);
        apply_command(&mut frame, &parse_command("raw 24 127").unwrap()).unwrap();
        assert_eq!(frame.bytes[24], 127);
        apply_command(&mut frame, &parse_command("clear").unwrap()).unwrap();
        assert_eq!(frame.bytes[25], 0);
        assert_eq!(frame.bytes[21], 0);
        assert!(frame.dirty);
    }

    #[test]
    fn disp_maps_segment_masks_to_report_bytes() {
        let mut frame = FrameState::new();
        // Mask bit order g,c,b,a,f,e,d -> report bytes dot,g,c,b,a,f,e,d.
        // '0' = a|b|c|d|e|f = 126: everything except g (bit 0).
        apply_command(
            &mut frame,
            &parse_command("disp 0 126 0 1 60").unwrap(),
        )
        .unwrap();
        // Right digit (base 1): dot on at 60, g off, c,b,a,f,e,d at 60.
        assert_eq!(frame.bytes[1], 60); // dot
        assert_eq!(frame.bytes[2], 0); // g
        for offset in 3..=8 {
            assert_eq!(frame.bytes[offset], 60);
        }
        // Left digit (base 9): mask 0 and no dot -> all off.
        for offset in 9..=16 {
            assert_eq!(frame.bytes[offset], 0);
        }
        // Full mask 127 with both dots at full brightness.
        frame.clear();
        apply_command(
            &mut frame,
            &parse_command("disp 127 127 1 1 127").unwrap(),
        )
        .unwrap();
        for offset in 1..=16 {
            assert_eq!(frame.bytes[offset], 127);
        }
    }

    #[test]
    fn bottom_led_halves_map_bottom_up() {
        let mut frame = FrameState::new();
        frame.set_bottom(0, 11, 22); // S1
        frame.set_bottom(3, 33, 44); // S4
        assert_eq!(frame.bytes[79], 11);
        assert_eq!(frame.bytes[80], 22);
        assert_eq!(frame.bytes[73], 33);
        assert_eq!(frame.bytes[74], 44);
    }

    #[test]
    fn rejects_bad_commands() {
        assert!(parse_command("pad 16 1 2 3").is_err());
        assert!(parse_command("pad -1 1 2 3").is_err());
        assert!(parse_command("pad 0 128 0 0").is_err());
        assert!(parse_command("btn shift 128").is_err());
        assert!(parse_command("bottom 5 1 2").is_err());
        assert!(parse_command("disp 128 0 0 0 127").is_err());
        assert!(parse_command("disp 0 0 2 0 127").is_err());
        assert!(parse_command("raw 0 1").is_err());
        assert!(parse_command("raw 81 1").is_err());
        assert!(parse_command("unknown").is_err());
        let mut frame = FrameState::new();
        let command = parse_command("btn nope 127").unwrap();
        assert!(apply_command(&mut frame, &command).is_err());
    }

    #[test]
    fn loop_wait_hits_frame_and_keepalive_deadlines() {
        fn first_write_offset(fps: u32) -> Duration {
            let interval = frame_interval(fps);
            let mut elapsed = Duration::ZERO;
            while elapsed < interval {
                let wait = loop_wait(true, elapsed, interval);
                assert!(!wait.is_zero());
                elapsed += wait;
            }
            elapsed
        }
        assert_eq!(first_write_offset(60), Duration::from_millis(16));
        assert_eq!(first_write_offset(30), Duration::from_millis(33));
        assert_eq!(first_write_offset(240), Duration::from_millis(4));
        assert_eq!(
            loop_wait(false, Duration::from_millis(0), Duration::from_millis(16)),
            Duration::from_millis(10)
        );
        assert_eq!(
            loop_wait(false, Duration::from_millis(997), Duration::from_millis(16)),
            Duration::from_millis(3)
        );
    }

    #[test]
    fn frame_interval_derives_from_fps() {
        assert_eq!(frame_interval(60), Duration::from_millis(16));
        assert_eq!(frame_interval(30), Duration::from_millis(33));
        assert_eq!(frame_interval(1), Duration::from_millis(1000));
        assert_eq!(frame_interval(240), Duration::from_millis(4));
    }

    #[test]
    fn watch_mode_never_writes_frames_or_keepalive() {
        assert!(!mode_writes_frames(Mode::Watch));
        assert!(!mode_writes_frames(Mode::List));
        assert!(!mode_writes_frames(Mode::TestLights));
        assert!(mode_writes_frames(Mode::Bridge));
        let interval = frame_interval(60);
        // Watch mode never writes even when dirty or past keepalive.
        assert!(!should_write_frame(
            true,
            true,
            Duration::from_secs(5),
            interval
        ));
        assert!(!should_write_frame(
            true,
            false,
            Duration::from_secs(5),
            interval
        ));
        // Bridge mode still writes dirty frames on the frame deadline and
        // writes keepalives every second.
        assert!(should_write_frame(
            false,
            true,
            interval,
            interval
        ));
        assert!(!should_write_frame(
            false,
            true,
            Duration::from_millis(15),
            interval
        ));
        assert!(!should_write_frame(
            false,
            false,
            Duration::from_millis(999),
            interval
        ));
        assert!(should_write_frame(
            false,
            false,
            KEEPALIVE_INTERVAL,
            interval
        ));
        assert!(should_write_frame(
            false,
            true,
            KEEPALIVE_INTERVAL,
            interval
        ));
    }

    fn watch_test_runtime(shared: &'static Shared, watch: bool) -> HidRuntime {
        HidRuntime {
            shared,
            midi: None,
            channel: DEFAULT_CHANNEL,
            watch,
            verbose: false,
            manager: std::ptr::null_mut(),
            device: None,
            report_buffer: Box::new([0u8; 256]),
            prev: InputState::default(),
            initialized: false,
            down_cc: HashMap::new(),
            open_options: 0,
            knob_values: Analog14::new(),
            fader_values: Analog14::new(),
            pending_knobs: [None; 4],
            pending_faders: [None; 4],
            last_analog_flush: Instant::now() - ANALOG_MIDI_INTERVAL,
        }
    }

    #[test]
    fn watch_mode_mark_dirty_is_a_noop() {
        let shared: &'static Shared = Box::leak(Box::new(Shared {
            frame: Mutex::new(FrameState::new()),
            dirty: AtomicBool::new(false),
            stop: AtomicBool::new(false),
            verbose: false,
            run_loop: AtomicPtr::new(std::ptr::null_mut()),
        }));
        let watch_runtime = watch_test_runtime(shared, true);
        watch_runtime.mark_dirty();
        assert!(!shared.dirty.load(Ordering::SeqCst));
        let bridge_runtime = watch_test_runtime(shared, false);
        bridge_runtime.mark_dirty();
        assert!(shared.dirty.load(Ordering::SeqCst));
        // Watch loops never wait on a frame/keepalive deadline; the pure
        // scheduling decision leaves them unwritten.
        assert!(!should_write_frame(
            watch_runtime.watch,
            shared.dirty.load(Ordering::SeqCst),
            Duration::ZERO,
            frame_interval(60)
        ));
    }
    #[test]
    fn parses_pulse_commands() {
        assert!(matches!(
            parse_command("pulse 3 120 50 0 127 0"),
            Ok(Command::Pulse {
                index: 3,
                delay_ms: 120,
                duration_ms: 50,
                r: 0,
                g: 127,
                b: 0
            })
        ));
        assert!(matches!(parse_command("pulsereplace"), Ok(Command::PulseReplace)));
        assert!(matches!(
            parse_command("pulseclear"),
            Ok(Command::PulseClear {
                scopes: PulseScopes {
                    pads: true,
                    leds: true,
                    buttons: true
                }
            })
        ));
        assert!(matches!(
            parse_command("pulseclear pads"),
            Ok(Command::PulseClear {
                scopes: PulseScopes {
                    pads: true,
                    leds: false,
                    buttons: false
                }
            })
        ));
        assert!(matches!(
            parse_command("pulseclear leds buttons"),
            Ok(Command::PulseClear {
                scopes: PulseScopes {
                    pads: false,
                    leds: true,
                    buttons: true
                }
            })
        ));
        assert!(parse_command("pulseclear nonsense").is_err());
        assert!(parse_command("pulse 16 0 50 0 127 0").is_err());
        assert!(parse_command("pulse 1 20000 50 0 127 0").is_err());
        assert!(parse_command("pulse 1 0 0 0 127 0").is_err());
        assert!(parse_command("pulse 1 0 50 0 128 0").is_err());
    }

    #[test]
    fn parses_ledpulse_commands() {
        assert!(matches!(
            parse_command("ledpulse 2 120 250 127"),
            Ok(Command::LedPulse {
                index: 1,
                delay_ms: 120,
                duration_ms: 250,
                value: 127
            })
        ));
        assert!(parse_command("ledpulse 0 0 50 127").is_err());
        assert!(parse_command("ledpulse 5 0 50 127").is_err());
        assert!(parse_command("ledpulse 1 20000 50 127").is_err());
        assert!(parse_command("ledpulse 1 0 0 127").is_err());
        assert!(parse_command("ledpulse 1 0 50 128").is_err());
    }

    #[test]
    fn parses_btnpulse_commands() {
        assert!(matches!(
            parse_command("btnpulse sync 100 100 127"),
            Ok(Command::BtnPulse {
                offset: 24,
                bit: 0,
                delay_ms: 100,
                duration_ms: 100,
                value: 127
            })
        ));
        assert!(parse_command("btnpulse nope 0 50 127").is_err());
        assert!(parse_command("btnpulse sync 20000 50 127").is_err());
        assert!(parse_command("btnpulse sync 0 0 127").is_err());
        assert!(parse_command("btnpulse sync 0 50 128").is_err());
    }

    #[test]
    fn btnpulse_overrides_button_led_until_deadline() {
        let mut frame = FrameState::new();
        frame.set_button("sync", 20).unwrap();
        let base = Instant::now();
        frame.add_pulse_at(
            base,
            Duration::from_millis(100),
            PulseTarget::Button { offset: 24, bit: 0 },
            127,
            0,
            0,
        );
        assert_eq!(frame.button_mask(base), 1);
        assert_eq!(frame.pulse_mask(base), 0);
        assert_eq!(frame.led_mask(base), 0);
        let active = frame.output_bytes(base + Duration::from_millis(5));
        assert_eq!(active[24], 127);
        let after = frame.output_bytes(base + Duration::from_millis(150));
        assert_eq!(after[24], 20);
        assert_eq!(frame.button_mask(base + Duration::from_millis(150)), 0);
    }

    #[test]
    fn ledpulse_overrides_bottom_led_halves_until_deadline() {
        let mut frame = FrameState::new();
        frame.set_bottom(1, 0, 0);
        let base = Instant::now();
        frame.add_pulse_at(
            base,
            Duration::from_millis(250),
            PulseTarget::Led(1),
            127,
            0,
            0,
        );
        assert_eq!(frame.led_mask(base), 1 << 1);
        assert_eq!(frame.pulse_mask(base), 0);
        let active = frame.output_bytes(base + Duration::from_millis(10));
        // Bottom LED 2 (index 1) lives at offset 73 + 2*(3-1) = 77.
        assert_eq!((active[77], active[78]), (127, 127));
        let after = frame.output_bytes(base + Duration::from_millis(300));
        assert_eq!((after[77], after[78]), (0, 0));
        assert_eq!(frame.led_mask(base + Duration::from_millis(300)), 0);
    }

    #[test]
    fn pulse_overrides_pad_until_deadline_without_masking_white() {
        let mut frame = FrameState::new();
        frame.set_pad(1, 0, 0, 127);
        frame.set_pad(2, 127, 127, 127);
        let base = Instant::now();
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(1), 0, 127, 0);
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(2), 0, 127, 0);
        let active = frame.output_bytes(base + Duration::from_millis(10));
        let offset1 = 25 + 3;
        assert_eq!((active[offset1 + 1], active[offset1 + 2], active[offset1]), (0, 127, 0));
        let offset2 = 25 + 6;
        assert_eq!((active[offset2 + 1], active[offset2 + 2], active[offset2]), (127, 127, 127));
        let after = frame.output_bytes(base + Duration::from_millis(60));
        assert_eq!((after[offset1 + 1], after[offset1 + 2], after[offset1]), (0, 0, 127));
    }

    #[test]
    fn pulse_replace_keeps_active_and_drops_pending() {
        let mut frame = FrameState::new();
        let base = Instant::now();
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(0), 0, 127, 0);
        frame.add_pulse_at(base + Duration::from_millis(200), Duration::from_millis(50), PulseTarget::Pad(1), 0, 127, 0);
        let now = base + Duration::from_millis(10);
        frame.clear_pulses(now, false, PulseScopes::all());
        assert_eq!(frame.pulses.len(), 1);
        assert_eq!(frame.pulses[0].target, PulseTarget::Pad(0));
        frame.clear_pulses(now, true, PulseScopes::all());
        assert!(frame.pulses.is_empty());
    }

    #[test]
    fn pulse_mask_tracks_pad_events_for_edge_writes() {
        let mut frame = FrameState::new();
        let base = Instant::now();
        assert_eq!(frame.pulse_mask(base), 0);
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(1), 0, 127, 0);
        frame.add_pulse_at(
            base + Duration::from_millis(20),
            Duration::from_millis(30),
            PulseTarget::Pad(4),
            0,
            127,
            0,
        );
        assert_eq!(frame.pulse_mask(base), 1 << 1);
        assert_eq!(
            frame.pulse_mask(base + Duration::from_millis(10)),
            1 << 1
        );
        assert_eq!(
            frame.pulse_mask(base + Duration::from_millis(25)),
            (1 << 1) | (1 << 4)
        );
        assert_eq!(
            frame.pulse_mask(base + Duration::from_millis(55)),
            0
        );
    }

    #[test]
    fn scoped_pulse_clear_only_drops_its_own_targets() {
        let mut frame = FrameState::new();
        let base = Instant::now();
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(0), 0, 127, 0);
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Led(1), 127, 0, 0);
        frame.add_pulse_at(
            base,
            Duration::from_millis(50),
            PulseTarget::Button { offset: 24, bit: 0 },
            127,
            0,
            0,
        );
        // Clearing only pads keeps the LED and button pulses running.
        frame.clear_pulses(
            base,
            true,
            PulseScopes {
                pads: true,
                leds: false,
                buttons: false,
            },
        );
        assert_eq!(frame.pulses.len(), 2);
        assert_eq!(frame.pulse_mask(base), 0);
        assert_eq!(frame.led_mask(base), 1 << 1);
        assert_eq!(frame.button_mask(base), 1);
    }

    #[test]
    fn pulse_clear_and_refresh_prune_expired() {
        let mut frame = FrameState::new();
        let base = Instant::now();
        frame.add_pulse_at(base, Duration::from_millis(50), PulseTarget::Pad(4), 0, 127, 0);
        assert!(frame.refresh_pulses(base + Duration::from_millis(10)));
        assert!(!frame.refresh_pulses(base + Duration::from_millis(60)));
        assert!(frame.pulses.is_empty());
    }

}
