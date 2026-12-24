use std::ffi::{c_void, CStr, CString};
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicBool, Ordering};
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

const BUTTON_MAP: &[(u16, u8, &str)] = &[
    (BTN_SYNC, 12, "sync"),
    (BTN_QUANT, 13, "quant"),
    (BTN_CAPTURE, 14, "capture"),
    (BTN_REVERSE, 15, "reverse"),
    (BTN_TYPE, 16, "type"),
    (BTN_SIZE, 17, "size"),
    (BTN_BROWSE, 18, "browse"),
    (BTN_SHIFT, 19, "shift"),
    (BTN_BOTTOM1, 37, "s1"),
    (BTN_BOTTOM2, 38, "s2"),
    (BTN_BOTTOM3, 39, "s3"),
    (BTN_BOTTOM4, 40, "s4"),
    (BTN_ENCODER_PUSH, 41, "encoder_push"),
];

const TOP_LED_BUTTONS: &[(&str, usize)] = &[
    ("browse", 17),
    ("size", 18),
    ("type", 19),
    ("reverse", 20),
    ("shift", 21),
    ("capture", 22),
    ("quant", 23),
    ("sync", 24),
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
    static kCFRunLoopDefaultMode: CFStringRef;
    static kCFTypeDictionaryKeyCallBacks: u8;
    static kCFTypeDictionaryValueCallBacks: u8;
}

#[link(name = "IOKit", kind = "framework")]
extern "C" {
    fn IOHIDManagerCreate(alloc: CFAllocatorRef, options: IOOptionBits) -> IOHIDManagerRef;
    fn IOHIDManagerSetDeviceMatching(manager: IOHIDManagerRef, matching: CFDictionaryRef);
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
    fn IOHIDDeviceScheduleWithRunLoop(
        device: IOHIDDeviceRef,
        run_loop: CFRunLoopRef,
        run_loop_mode: CFStringRef,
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

fn encoder_delta(prev: u8, next: u8) -> i32 {
    let diff = (next as i32 - prev as i32 + 128).rem_euclid(256) - 128;
    diff.clamp(-63, 63)
}

fn scale12(raw: u16) -> u8 {
    let value = raw.min(4087) as f64 / 4087.0 * 127.0;
    (value.round() as i64).clamp(0, 127) as u8
}

#[derive(Clone)]
struct FrameState {
    bytes: [u8; OUTPUT_REPORT_LEN],
    dirty: bool,
}

impl FrameState {
    fn new() -> Self {
        let mut bytes = [0u8; OUTPUT_REPORT_LEN];
        bytes[0] = OUTPUT_REPORT_ID;
        Self {
            bytes,
            dirty: false,
        }
    }

    fn clear(&mut self) {
        self.bytes[1..].fill(0);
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

    fn digit_base(digit: Digit) -> usize {
        match digit {
            Digit::Left => 9,
            Digit::Right => 1,
        }
    }

    fn set_segment_index(&mut self, digit: Digit, seg_index: u8, value: u8) {
        if seg_index > 7 {
            return;
        }
        let offset = Self::digit_base(digit) + seg_index as usize;
        self.bytes[offset] = value & 0x7F;
        self.dirty = true;
    }

    fn set_glyph(&mut self, digit: Digit, ch: char, value: u8) -> Result<(), String> {
        let segments = glyph_segments(ch)
            .ok_or_else(|| format!("unsupported glyph for {:?}", ch.to_string()))?;
        let base = Self::digit_base(digit);
        self.bytes[base..base + 8].fill(0);
        for seg in segments {
            self.bytes[base + *seg as usize] = value & 0x7F;
        }
        self.dirty = true;
        Ok(())
    }
}

fn glyph_segments(ch: char) -> Option<&'static [u8]> {
    match ch {
        '0' => Some(&[4, 3, 2, 7, 6, 5]),
        '1' => Some(&[3, 2]),
        '2' => Some(&[4, 3, 1, 6, 7]),
        '3' => Some(&[4, 3, 1, 2, 7]),
        '4' => Some(&[5, 1, 3, 2]),
        '5' | 'S' => Some(&[4, 5, 1, 2, 7]),
        '6' => Some(&[4, 5, 1, 6, 7, 2]),
        '7' => Some(&[4, 3, 2]),
        '8' => Some(&[4, 3, 2, 7, 6, 5, 1]),
        '9' => Some(&[4, 3, 2, 7, 5, 1]),
        'A' => Some(&[4, 3, 2, 6, 5, 1]),
        'b' => Some(&[5, 1, 6, 7, 2]),
        'C' => Some(&[4, 5, 6, 7]),
        'd' => Some(&[3, 1, 6, 7, 2]),
        'E' => Some(&[4, 5, 1, 6, 7]),
        'F' => Some(&[4, 5, 1, 6]),
        'H' => Some(&[3, 2, 6, 5, 1]),
        'L' => Some(&[5, 6, 7]),
        'n' => Some(&[2, 6, 1]),
        'o' => Some(&[2, 7, 6, 1]),
        'P' => Some(&[4, 3, 5, 1, 6]),
        'r' => Some(&[1, 6]),
        't' => Some(&[5, 1, 6, 7]),
        'U' => Some(&[3, 2, 7, 6, 5]),
        'y' => Some(&[3, 2, 7, 5, 1]),
        '-' => Some(&[1]),
        ' ' => Some(&[]),
        _ => None,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Digit {
    Left,
    Right,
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
    Seg {
        digit: Digit,
        seg: u8,
        value: u8,
    },
    Glyph {
        digit: Digit,
        ch: char,
        value: u8,
    },
    Raw {
        offset: usize,
        value: u8,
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

fn parse_digit(s: &str) -> Result<Digit, String> {
    match s {
        "left" => Ok(Digit::Left),
        "right" => Ok(Digit::Right),
        _ => Err(format!("digit must be left or right: {}", s)),
    }
}

fn segment_index(s: &str) -> Option<u8> {
    match s {
        "dot" | "dp" => Some(0),
        "g" => Some(1),
        "c" => Some(2),
        "b" => Some(3),
        "a" => Some(4),
        "f" => Some(5),
        "e" => Some(6),
        "d" => Some(7),
        _ => None,
    }
}

fn parse_glyph_token(s: &str) -> Result<char, String> {
    if s.chars().count() == 1 {
        return Ok(s.chars().next().unwrap());
    }
    match s {
        "space" | "blank" => Ok(' '),
        _ => Err(format!("glyph must be one character: {}", s)),
    }
}

fn parse_command(line: &str) -> Result<Command, String> {
    let parts: Vec<&str> = line.split_whitespace().collect();
    match parts.as_slice() {
        ["clear"] => Ok(Command::Clear),
        ["resend"] => Ok(Command::Resend),
        ["ping"] => Ok(Command::Ping),
        ["quit"] => Ok(Command::Quit),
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
        ["seg", digit, seg, v] => {
            let digit = parse_digit(digit)?;
            let seg = segment_index(seg).ok_or_else(|| format!("unknown segment: {}", seg))?;
            Ok(Command::Seg {
                digit,
                seg,
                value: parse_u8_127(v, "brightness")?,
            })
        }
        ["glyph", digit, ch, v] => Ok(Command::Glyph {
            digit: parse_digit(digit)?,
            ch: parse_glyph_token(ch)?,
            value: parse_u8_127(v, "brightness")?,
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
        Command::Pad { index, r, g, b } => frame.set_pad(*index, *r, *g, *b),
        Command::Btn { name, value } => frame.set_button(name, *value)?,
        Command::Bottom { index, a, b } => frame.set_bottom(*index, *a, *b),
        Command::Seg {
            digit,
            seg,
            value,
        } => frame.set_segment_index(*digit, *seg, *value),
        Command::Glyph { digit, ch, value } => frame.set_glyph(*digit, *ch, *value)?,
        Command::Raw { offset, value } => frame.set_led(*offset, *value),
        Command::Clear => frame.clear(),
        Command::Resend => frame.dirty = true,
        Command::Ping | Command::Quit => {}
    }
    Ok(())
}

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
}

#[repr(align(8))]
struct AlignedBuffer([u8; 1024]);

struct Shared {
    frame: Mutex<FrameState>,
    stop: AtomicBool,
    verbose: bool,
}

struct HidContext {
    shared: &'static Shared,
    prev: InputState,
    initialized: bool,
    midi: Option<MidiOut>,
    channel: u8,
    watch: bool,
    verbose: bool,
}

impl HidContext {
    fn on_report(&mut self, state: InputState) {
        let base = if self.initialized {
            self.prev
        } else {
            let mut b = InputState::default();
            b.knobs = state.knobs;
            b.faders = state.faders;
            b.encoder = state.encoder;
            b
        };
        self.emit_diff(base, state);
        self.prev = state;
        self.initialized = true;
        if let Ok(mut frame) = self.shared.frame.lock() {
            frame.dirty = true;
        }
    }

    fn emit_diff(&self, old: InputState, new: InputState) {
        for i in 0..16 {
            let was = pad_bit(old.pads, i);
            let now = pad_bit(new.pads, i);
            if was != now {
                self.report_event(format!("pad {} {}", i, if now { "down" } else { "up" }));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, 20 + i as u8, if now { 127 } else { 0 });
                }
            }
        }
        for &(flag, cc, name) in BUTTON_MAP {
            let was = old.buttons & flag != 0;
            let now = new.buttons & flag != 0;
            if was != now {
                self.report_event(format!("btn {} {}", name, if now { "down" } else { "up" }));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, cc, if now { 127 } else { 0 });
                }
            }
        }
        for i in 0..4 {
            if old.knobs[i] != new.knobs[i] {
                let v = scale12(new.knobs[i]);
                self.report_event(format!("knob {} {} (cc {})", i, new.knobs[i], v));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, 2 + i as u8, v);
                }
            }
            if old.faders[i] != new.faders[i] {
                let v = scale12(new.faders[i]);
                self.report_event(format!("fader {} {} (cc {})", i, new.faders[i], v));
                if let Some(midi) = &self.midi {
                    midi.cc(self.channel, 6 + i as u8, v);
                }
            }
        }
        if old.encoder != new.encoder {
            let delta = encoder_delta(old.encoder, new.encoder);
            if delta != 0 {
                self.report_event(format!(
                    "encoder {:+} (counter {})",
                    delta, new.encoder
                ));
                if let Some(midi) = &self.midi {
                    let relative = if delta > 0 {
                        delta as u8
                    } else {
                        (128 + delta) as u8
                    };
                    midi.cc(self.channel, 42, relative);
                }
            }
        }
    }

    fn report_event(&self, line: String) {
        if self.watch {
            println!("{}", line);
        } else if self.verbose {
            eprintln!("{}", line);
        }
    }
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
    let context = unsafe { &mut *(context as *mut HidContext) };
    let data = unsafe { std::slice::from_raw_parts(report, report_length as usize) };
    let full = with_id(report_id as u8, data);
    if let Some(state) = decode_input(&full) {
        context.on_report(state);
    }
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
    if CFNumberGetValue(value as CFNumberRef, KCF_NUMBER_SINT32, &mut out as *mut i32 as *mut c_void)
        != 0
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
    if let Some(position) = devices
        .iter()
        .position(|d| d.usage_page == 0x1FF && d.usage == 0x1)
    {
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
    interval_ms: u64,
}

fn set_mode(slot: &mut Option<Mode>, mode: Mode) -> Result<(), String> {
    if slot.is_some() {
        return Err("choose one mode: --list, --test-lights, --watch, or --bridge".to_string());
    }
    *slot = Some(mode);
    Ok(())
}

fn take_value(
    iter: &mut impl Iterator<Item = String>,
    flag: &str,
) -> Result<String, String> {
    iter.next()
        .ok_or_else(|| format!("{} requires a value", flag))
}

fn parse_args() -> Result<Options, String> {
    let mut mode: Option<Mode> = None;
    let mut options = Options {
        mode: Mode::Help,
        seize: false,
        midi_dest: None,
        channel: 12,
        verbose: false,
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
            "--interval-ms" => {
                let raw = take_value(&mut iter, "--interval-ms")?;
                options.interval_ms = raw
                    .parse()
                    .map_err(|_| format!("invalid --interval-ms: {}", raw))?;
            }
            other => return Err(format!("unknown argument: {}", other)),
        }
    }
    options.mode = mode.unwrap_or(Mode::Help);
    Ok(options)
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

    let mut frame = FrameState::new();
    frame.bytes[1..17].fill(127);
    steps.push(("all display segments on".to_string(), frame.bytes));

    let mut frame = FrameState::new();
    frame.set_glyph(Digit::Left, 'L', 127).unwrap();
    frame.set_glyph(Digit::Right, 'r', 127).unwrap();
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
    for (_, offset) in TOP_LED_BUTTONS {
        frame.set_led(*offset, 127);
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

fn spawn_stdin_thread(shared: &'static Shared) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let stdin = io::stdin();
        let mut reader = stdin.lock();
        let mut line = String::new();
        loop {
            line.clear();
            match reader.read_line(&mut line) {
                Ok(0) => {
                    shared.stop.store(true, Ordering::SeqCst);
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
                            break;
                        }
                        Ok(command) => {
                            let result = match shared.frame.lock() {
                                Ok(mut frame) => apply_command(&mut frame, &command),
                                Err(_) => break,
                            };
                            if let Err(error) = result {
                                eprintln!("ERROR {}", error);
                            } else if shared.verbose {
                                eprintln!("ok {}", trimmed);
                            }
                        }
                        Err(error) => eprintln!("ERROR {}", error),
                    }
                }
                Err(error) => {
                    eprintln!("stdin error: {}", error);
                    shared.stop.store(true, Ordering::SeqCst);
                    break;
                }
            }
        }
    })
}

fn run_live(device: IOHIDDeviceRef, serial: &str, options: Options) -> Result<(), String> {
    let midi = match &options.midi_dest {
        Some(dest) => Some(MidiOut::new(dest)?),
        None => None,
    };
    let shared: &'static Shared = Box::leak(Box::new(Shared {
        frame: Mutex::new(FrameState::new()),
        stop: AtomicBool::new(false),
        verbose: options.verbose,
    }));
    let bridge = options.mode == Mode::Bridge;
    let watch = options.mode == Mode::Watch;
    let mut context = HidContext {
        shared,
        prev: InputState::default(),
        initialized: false,
        midi,
        channel: options.channel,
        watch,
        verbose: options.verbose,
    };
    let report_buffer: &'static mut [u8] = Box::leak(vec![0u8; 256].into_boxed_slice());
    unsafe {
        IOHIDDeviceRegisterInputReportCallback(
            device,
            report_buffer.as_mut_ptr(),
            report_buffer.len() as CFIndex,
            input_report_callback,
            &mut context as *mut HidContext as *mut c_void,
        );
        IOHIDDeviceScheduleWithRunLoop(device, CFRunLoopGetCurrent(), kCFRunLoopDefaultMode);
    }
    if bridge {
        let midi_name = context
            .midi
            .as_ref()
            .map(|m| m.name.clone())
            .unwrap_or_else(|| "none".to_string());
        println!("READY midi={} serial={}", midi_name, serial);
        let _ = io::stdout().flush();
        let _stdin_thread = spawn_stdin_thread(shared);
        return run_bridge_loop(device, shared, options.verbose);
    }
    eprintln!("watching F1 {} (Ctrl-C to stop)", serial);
    while !should_stop(shared) {
        unsafe {
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, 0);
        }
    }
    let _ = write_report(device, &FrameState::new().bytes);
    Ok(())
}

fn run_bridge_loop(
    device: IOHIDDeviceRef,
    shared: &'static Shared,
    verbose: bool,
) -> Result<(), String> {
    let mut last_flush = Instant::now();
    let mut last_write = Instant::now();
    while !should_stop(shared) {
        unsafe {
            CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, 0);
        }
        let now = Instant::now();
        let mut guard = match shared.frame.lock() {
            Ok(g) => g,
            Err(_) => break,
        };
        let flush_due = guard.dirty && now.duration_since(last_flush) >= Duration::from_millis(33);
        let keepalive_due = now.duration_since(last_write) >= Duration::from_millis(1000);
        if flush_due || keepalive_due {
            if let Err(error) = write_report(device, &guard.bytes) {
                if verbose {
                    eprintln!("write error: {}", error);
                }
            }
            guard.dirty = false;
            if flush_due {
                last_flush = now;
            }
            last_write = now;
        }
    }
    let _ = write_report(device, &FrameState::new().bytes);
    Ok(())
}

fn print_help() {
    println!(
        "f1-hid-helper: Kontrol F1 native HID spike\n\
         \n\
         modes:\n\
         \x20 --list                  list matching F1 HID interfaces\n\
         \x20 --test-lights           cycle pads, display segments and button LEDs\n\
         \x20 --watch                 print decoded controls (and send MIDI with --midi)\n\
         \x20 --bridge                read LED commands on stdin, send controls as MIDI\n\
         \n\
         options:\n\
         \x20 --seize                 open the HID device exclusively\n\
         \x20 --midi <substring>      CoreMIDI destination name (for example f1_hid_in)\n\
         \x20 --channel <0-15>        MIDI channel for --watch/--bridge (default 12)\n\
         \x20 --interval-ms <ms>       delay between --test-lights steps (default 600)\n\
         \x20 --verbose, -v           log input events to stderr in --bridge\n\
         \x20 --help, -h              this help\n\
         \n\
         stdin commands for --bridge:\n\
         \x20 pad <0-15> <r> <g> <b>\n\
         \x20 btn <name> <0-127>\n\
         \x20 bottom <1-4> <led_a> <led_b>\n\
         \x20 seg <left|right> <dot|g|c|b|a|f|e|d> <0-127>\n\
         \x20 glyph <left|right> <char|space> <0-127>\n\
         \x20 raw <1-80> <0-127>\n\
         \x20 clear | resend | ping | quit"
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
            "warning: Input Monitoring is not granted. Grant it in System Settings > Privacy & Security > Input Monitoring (for Terminal when testing by hand, or for the helper binary)."
        );
    }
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
        "no Kontrol F1 HID device found (VID 0x17CC, PID 0x1120). Connect the F1 in native mode.".to_string()
    })?;
    let device = found.device;
    let options_bits = if options.seize { IO_HID_OPTIONS_SEIZE } else { 0 };
    let open_result = unsafe { IOHIDDeviceOpen(device, options_bits) };
    if open_result != IO_RETURN_SUCCESS {
        return Err(format!(
            "IOHIDDeviceOpen failed ({}). Close Controller Editor/Traktor, disable NIHardwareAgent, or try --seize.",
            open_result
        ));
    }
    match options.mode {
        Mode::TestLights => run_test_lights(device, &found.serial, options.interval_ms)?,
        Mode::Watch | Mode::Bridge => run_live(device, &found.serial, options)?,
        Mode::List | Mode::Help => {}
    }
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
    fn scales_12_bit_to_7_bit() {
        assert_eq!(scale12(0), 0);
        assert_eq!(scale12(4087), 127);
        assert_eq!(scale12(2048), 64);
        assert_eq!(scale12(9000), 127);
    }

    #[test]
    fn applies_pad_and_button_commands() {
        let mut frame = FrameState::new();
        apply_command(&mut frame, &parse_command("pad 0 1 2 3").unwrap()).unwrap();
        assert_eq!(frame.bytes[25], 3);
        assert_eq!(frame.bytes[26], 1);
        assert_eq!(frame.bytes[27], 2);
        assert!(frame.dirty);
        apply_command(&mut frame, &parse_command("btn browse 100").unwrap()).unwrap();
        assert_eq!(frame.bytes[17], 100);
        apply_command(&mut frame, &parse_command("bottom 1 20 40").unwrap()).unwrap();
        assert_eq!(frame.bytes[79], 20);
        assert_eq!(frame.bytes[80], 40);
        apply_command(&mut frame, &parse_command("seg left a 64").unwrap()).unwrap();
        assert_eq!(frame.bytes[9 + 4], 64);
        apply_command(&mut frame, &parse_command("raw 80 7").unwrap()).unwrap();
        assert_eq!(frame.bytes[80], 7);
    }

    #[test]
    fn glyph_clears_other_segments() {
        let mut frame = FrameState::new();
        frame.set_segment_index(Digit::Right, 4, 127);
        frame.set_glyph(Digit::Right, '1', 90).unwrap();
        assert_eq!(frame.bytes[1 + 4], 0);
        assert_eq!(frame.bytes[1 + 3], 90);
        assert_eq!(frame.bytes[1 + 2], 90);
        assert!(frame.set_glyph(Digit::Left, 'z', 127).is_err());
    }

    #[test]
    fn rejects_bad_commands() {
        assert!(parse_command("pad 16 1 2 3").is_err());
        assert!(parse_command("seg middle a 1").is_err());
        assert!(parse_command("raw 0 1").is_err());
        assert!(parse_command("unknown").is_err());
        let mut frame = FrameState::new();
        let command = parse_command("btn nope 127").unwrap();
        assert!(apply_command(&mut frame, &command).is_err());
    }
}
