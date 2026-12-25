// maclayer compatibility runtime: the AVAudioPlayer part of AVFoundation (MCI on Windows).
// SPDX-License-Identifier: MIT
@_exported import Foundation
import MacLayerSupport

public protocol AVAudioPlayerDelegate: AnyObject {}

open class AVAudioPlayer: @unchecked Sendable {
    public let url: URL?
    public var volume: Float = 1
    public var numberOfLoops = 0
    public var rate: Float = 1
    public var enableRate = false
    public weak var delegate: AVAudioPlayerDelegate?
    public private(set) var isPlaying = false
    public var currentTime: TimeInterval = 0
    public var duration: TimeInterval { 0 }
    private let sound: MacLayerSound

    public init(contentsOf url: URL) throws {
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw NSError(domain: "AVAudioPlayer", code: 2, userInfo: [NSLocalizedDescriptionKey: "File not found"])
        }
        self.url = url
        sound = MacLayerSound(url: url)
    }

    public convenience init(contentsOf url: URL, fileTypeHint: String?) throws { try self.init(contentsOf: url) }

    public init(data: Data) throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
        try data.write(to: tmp)
        url = tmp
        sound = MacLayerSound(url: tmp)
    }

    @discardableResult public func prepareToPlay() -> Bool { true }
    @discardableResult public func play() -> Bool {
        isPlaying = sound.play(volume: volume, loop: numberOfLoops != 0)
        return isPlaying
    }
    public func pause() { sound.pause(); isPlaying = false }
    public func stop() { sound.stop(); isPlaying = false }
    public func setVolume(_ volume: Float, fadeDuration: TimeInterval) { self.volume = volume }
}
