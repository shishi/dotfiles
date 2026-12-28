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

let inputSourceID = CommandLine.arguments[1]
let filter = [kTISPropertyInputSourceID as String: inputSourceID] as CFDictionary
guard let sources = TISCreateInputSourceList(filter, false)?.takeRetainedValue() as? [TISInputSource],
      let source = sources.first else {
    FileHandle.standardError.write("select-input-source: input source is not enabled\n".data(using: .utf8)!)
    exit(1)
}

if inputSourceID == "net.mtgto.inputmethod.macSKK.hiragana",
   let currentSource = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
   let currentSourceID = TISGetInputSourceProperty(currentSource, kTISPropertyInputSourceID),
   Unmanaged<CFString>.fromOpaque(currentSourceID).takeUnretainedValue() as String == inputSourceID {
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

guard herdrIsStillFrontmost() else { exit(0) }
exit(TISSelectInputSource(source) == noErr ? 0 : 1)
