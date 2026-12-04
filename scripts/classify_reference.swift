// Screen for audible music with the on-device macOS SoundAnalysis classifier.
import Foundation
import SoundAnalysis

final class Listener: NSObject, SNResultsObserving {
    var musicPeak = 0.0
    var speechPeak = 0.0
    var windows = 0
    var error: Error?

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let result = result as? SNClassificationResult else { return }
        windows += 1
        for item in result.classifications {
            if item.identifier == "music" { musicPeak = max(musicPeak, item.confidence) }
            if item.identifier == "speech" { speechPeak = max(speechPeak, item.confidence) }
        }
    }
    func request(_ request: SNRequest, didFailWithError error: Error) { self.error = error }
}

let analyzer = try SNAudioFileAnalyzer(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
let observer = Listener()
try analyzer.add(request, withObserver: observer)
analyzer.analyze()
if let error = observer.error { throw error }
let data = try JSONSerialization.data(withJSONObject: [
    "windows": observer.windows, "music_peak": observer.musicPeak, "speech_peak": observer.speechPeak
])
print(String(decoding: data, as: UTF8.self))
