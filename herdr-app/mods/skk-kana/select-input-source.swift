import AppKit
import Carbon

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write("usage: select-input-source <input source ID>\n".data(using: .utf8)!)
    exit(64)
}

let herdrBundleID = "dev.herdr.app"
guard let herdr = NSWorkspace.shared.frontmostApplication,
      herdr.bundleIdentifier == herdrBundleID else {
    exit(0)
}
let herdrPID = herdr.processIdentifier

func herdrIsStillFrontmost() -> Bool {
    let frontmost = NSWorkspace.shared.frontmostApplication
    return frontmost?.bundleIdentifier == herdrBundleID && frontmost?.processIdentifier == herdrPID
}

func enabledSource(_ id: String) -> TISInputSource? {
    let filter = [kTISPropertyInputSourceID as String: id] as CFDictionary
    let sources = TISCreateInputSourceList(filter, false)?.takeRetainedValue() as? [TISInputSource]
    return sources?.first
}

func currentID() -> String? {
    guard let current = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
          let id = TISGetInputSourceProperty(current, kTISPropertyInputSourceID) else { return nil }
    return Unmanaged<CFString>.fromOpaque(id).takeUnretainedValue() as String
}

let inputSourceID = CommandLine.arguments[1]
guard let source = enabledSource(inputSourceID) else {
    FileHandle.standardError.write("select-input-source: input source is not enabled\n".data(using: .utf8)!)
    exit(1)
}

func sendKana() -> Never {
    guard CGPreflightPostEventAccess() || CGRequestPostEventAccess() else {
        exit(77)
    }
    let kanaKey = CGKeyCode(kVK_JIS_Kana)
    guard let keyDown = CGEvent(keyboardEventSource: nil, virtualKey: kanaKey, keyDown: true),
          let keyUp = CGEvent(keyboardEventSource: nil, virtualKey: kanaKey, keyDown: false) else {
        exit(1)
    }
    keyDown.flags = []
    keyUp.flags = []
    guard herdrIsStillFrontmost() else { exit(0) }
    keyDown.postToPid(herdrPID)
    keyUp.postToPid(herdrPID)
    exit(0)
}

var changes = 0
if inputSourceID == "net.mtgto.inputmethod.macSKK.hiragana", currentID() == inputSourceID {
    let asciiID = "net.mtgto.inputmethod.macSKK.ascii"
    guard let ascii = enabledSource(asciiID) else { sendKana() }
    guard herdrIsStillFrontmost() else { exit(0) }
    // The first notification can precede macSKK's keyboard layout update.
    let center = DistributedNotificationCenter.default()
    let changed = Notification.Name(kTISNotifySelectedKeyboardInputSourceChanged as String)
    let observer = center.addObserver(forName: changed, object: nil, queue: .main) { _ in
        MainActor.assumeIsolated { if currentID() == asciiID { changes += 1 } }
    }
    defer { center.removeObserver(observer) }
    guard TISSelectInputSource(ascii) == noErr else { exit(1) }
    let deadline = Date(timeIntervalSinceNow: 0.12)
    while changes < 2 && deadline.timeIntervalSinceNow > 0 {
        CFRunLoopRunInMode(.defaultMode, deadline.timeIntervalSinceNow, true)
    }
    guard currentID() == asciiID else { exit(1) }
}

guard herdrIsStillFrontmost() else { exit(0) }
exit(TISSelectInputSource(source) == noErr ? 0 : 1)
