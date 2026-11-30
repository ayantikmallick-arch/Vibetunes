import UIKit
import WebKit
import AVFoundation
import MediaPlayer
import SafariServices

class ViewController: UIViewController, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {

    private var webView: WKWebView!
    private var player: AVPlayer?
    private var timeObserver: Any?
    private var endObserver: NSObjectProtocol?

    private var currentTitle = "VibeTunes"
    private var currentArtist = "Streaming Music"
    private var currentAlbum = ""
    private var currentImageUrl = ""
    private var currentArtwork: MPMediaItemArtwork?
    private var currentIsPlaying = false
    private var currentDurationSec: Double = 0
    private var currentPositionSec: Double = 0

    private var nextUrl = ""
    private var nextTitle = ""
    private var nextArtist = ""
    private var nextAlbum = ""
    private var nextImageUrl = ""

    override var preferredStatusBarStyle: UIStatusBarStyle {
        return .lightContent
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 9/255, green: 10/255, blue: 13/255, alpha: 1.0)

        configureAudioSession()
        configureRemoteCommands()
        configureWebView()
    }

    private func configureAudioSession() {
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .default, options: [.allowAirPlay, .allowBluetooth])
            try session.setActive(true)
        } catch {
            print("AudioSession error: \(error)")
        }
    }

    private func configureWebView() {
        let ucc = WKUserContentController()
        ucc.add(self, name: "vibetunes")

        // Pre-seed persisted keys from UserDefaults synchronously before index.html runs
        let persistKeys = ["vibetunes_apk_user", "vibetunes_user_playlists", "vibetunes_play_later"]
        var preloadMap: [String: String] = [:]
        for k in persistKeys {
            if let v = UserDefaults.standard.string(forKey: "persist_" + k) {
                preloadMap[k] = v
            }
        }
        let ver = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "1.0.9"
        if let jsonData = try? JSONSerialization.data(withJSONObject: preloadMap, options: []),
           let jsonStr = String(data: jsonData, encoding: .utf8) {
            let seedJs = "window.__IOS_APP_VERSION__ = \"\(ver)\"; window.__IOS_PERSIST__ = \(jsonStr);"
            ucc.addUserScript(WKUserScript(source: seedJs, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }

        if let bridgePath = Bundle.main.path(forResource: "ios_bridge", ofType: "js"),
           let bridgeJs = try? String(contentsOfFile: bridgePath, encoding: .utf8) {
            ucc.addUserScript(WKUserScript(source: bridgeJs, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }

        let config = WKWebViewConfiguration()
        config.userContentController = ucc
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")

        webView = WKWebView(frame: .zero, configuration: config)
        webView.translatesAutoresizingMaskIntoConstraints = false
        webView.backgroundColor = UIColor(red: 9/255, green: 10/255, blue: 13/255, alpha: 1.0)
        webView.isOpaque = false
        webView.scrollView.bounces = false
        webView.navigationDelegate = self
        webView.uiDelegate = self
        view.addSubview(webView)

        NSLayoutConstraint.activate([
            webView.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            webView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            webView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.trailingAnchor)
        ])

        if let wwwUrl = Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "www") {
            let dirUrl = wwwUrl.deletingLastPathComponent()
            webView.loadFileURL(wwwUrl, allowingReadAccessTo: dirUrl)
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }

        switch action {
        case "playNativeAudio":
            let url = body["url"] as? String ?? ""
            applyMetadata(body)
            if !url.isEmpty { startNativePlayback(url) }

        case "preloadNextNativeTrack":
            nextUrl = body["url"] as? String ?? ""
            nextTitle = body["title"] as? String ?? ""
            nextArtist = body["artist"] as? String ?? ""
            nextAlbum = body["album"] as? String ?? ""
            nextImageUrl = body["imageUrl"] as? String ?? ""

        case "toggleNativePlayPause":
            toggleNative()

        case "seekNativeAudio":
            let posMs = body["posMs"] as? Double ?? 0
            seekNative(posSec: posMs / 1000.0)

        case "stopNativeAudio":
            stopNative()

        case "updateMediaNotification":
            applyMetadata(body)
            if let p = body["isPlaying"] as? Bool { currentIsPlaying = p }
            if let d = body["durationMs"] as? Double, d > 0 { currentDurationSec = d / 1000.0 }
            if let pos = body["positionMs"] as? Double, pos >= 0 { currentPositionSec = pos / 1000.0 }
            updateNowPlayingInfo()

        case "savePersistentValue":
            if let key = body["key"] as? String, let val = body["val"] as? String {
                UserDefaults.standard.set(val, forKey: "persist_" + key)
            }

        case "openExternalUrl":
            if let urlStr = body["url"] as? String, let url = URL(string: urlStr) {
                DispatchQueue.main.async {
                    let safari = SFSafariViewController(url: url)
                    self.present(safari, animated: true)
                }
            }

        case "showToast":
            if let msg = body["message"] as? String, !msg.isEmpty {
                showToastBanner(msg)
            }

        default:
            break
        }
    }

    private func applyMetadata(_ dict: [String: Any]) {
        if let t = dict["title"] as? String, !t.isEmpty { currentTitle = t }
        if let a = dict["artist"] as? String, !a.isEmpty { currentArtist = a }
        if let al = dict["album"] as? String { currentAlbum = al }
        let img = (dict["imageUrl"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if !img.isEmpty && img != currentImageUrl {
            currentImageUrl = img
            currentArtwork = nil
            fetchArtworkAsync(img)
        }
    }

    private func startNativePlayback(_ urlStr: String) {
        guard let url = URL(string: urlStr) else {
            evalJs("if(window.__onNativePlaybackError) window.__onNativePlaybackError();")
            return
        }
        cleanupObservers()

        let item = AVPlayerItem(url: url)
        if player == nil {
            player = AVPlayer(playerItem: item)
        } else {
            player?.replaceCurrentItem(with: item)
        }
        currentIsPlaying = true
        currentPositionSec = 0
        currentDurationSec = 0
        player?.play()
        updateNowPlayingInfo()

        let interval = CMTime(seconds: 0.4, preferredTimescale: CMTimeScale(NSEC_PER_SEC))
        timeObserver = player?.addPeriodicTimeObserver(forInterval: interval, queue: .main) { [weak self] time in
            guard let self = self, let p = self.player, let curItem = p.currentItem else { return }
            let pos = CMTimeGetSeconds(time)
            let dur = CMTimeGetSeconds(curItem.duration)
            if pos.isFinite { self.currentPositionSec = max(0, pos) }
            if dur.isFinite && dur > 0 { self.currentDurationSec = dur }
            self.updateNowPlayingInfo()
            self.evalJs("if(window.__onNativeTimeUpdate) window.__onNativeTimeUpdate(\(self.currentPositionSec),\(self.currentDurationSec));")
        }

        endObserver = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime,
            object: item,
            queue: .main
        ) { [weak self] _ in
            guard let self = self else { return }
            self.currentIsPlaying = false
            if !self.nextUrl.isEmpty {
                let u = self.nextUrl
                if !self.nextTitle.isEmpty { self.currentTitle = self.nextTitle }
                if !self.nextArtist.isEmpty { self.currentArtist = self.nextArtist }
                self.currentAlbum = self.nextAlbum
                if !self.nextImageUrl.isEmpty && self.nextImageUrl != self.currentImageUrl {
                    self.currentImageUrl = self.nextImageUrl
                    self.currentArtwork = nil
                    self.fetchArtworkAsync(self.nextImageUrl)
                }
                self.nextUrl = ""
                self.startNativePlayback(u)
                self.evalJs("if(window.__onNativeTrackAutoAdvanced) window.__onNativeTrackAutoAdvanced();")
            } else {
                self.updateNowPlayingInfo()
                self.evalJs("if(window.__onNativeTrackEnded) window.__onNativeTrackEnded();")
            }
        }

        evalJs("if(window.__onNativePlaybackState) window.__onNativePlaybackState(true,0,\(currentDurationSec));")
    }

    private func toggleNative() {
        guard let p = player else { return }
        if currentIsPlaying {
            p.pause()
            currentIsPlaying = false
        } else {
            p.play()
            currentIsPlaying = true
        }
        updateNowPlayingInfo()
        evalJs("if(window.__onNativePlaybackState) window.__onNativePlaybackState(\(currentIsPlaying ? "true" : "false"),\(currentPositionSec),\(currentDurationSec));")
    }

    private func seekNative(posSec: Double) {
        guard let p = player else { return }
        let target = CMTime(seconds: max(0, posSec), preferredTimescale: CMTimeScale(NSEC_PER_SEC))
        p.seek(to: target) { [weak self] _ in
            guard let self = self else { return }
            self.currentPositionSec = max(0, posSec)
            self.updateNowPlayingInfo()
        }
    }

    private func stopNative() {
        cleanupObservers()
        player?.pause()
        player?.replaceCurrentItem(with: nil)
        currentIsPlaying = false
    }

    private func cleanupObservers() {
        if let obs = timeObserver, let p = player {
            p.removeTimeObserver(obs)
            timeObserver = nil
        }
        if let endObs = endObserver {
            NotificationCenter.default.removeObserver(endObs)
            endObserver = nil
        }
    }

    private func configureRemoteCommands() {
        let rc = MPRemoteCommandCenter.shared()
        rc.playCommand.addTarget { [weak self] _ in self?.toggleNative(); return .success }
        rc.pauseCommand.addTarget { [weak self] _ in self?.toggleNative(); return .success }
        rc.nextTrackCommand.addTarget { [weak self] _ in
            self?.evalJs("if(typeof playNextTrack==='function') playNextTrack();")
            return .success
        }
        rc.previousTrackCommand.addTarget { [weak self] _ in
            self?.evalJs("if(typeof playPrevTrack==='function') playPrevTrack();")
            return .success
        }
        rc.changePlaybackPositionCommand.addTarget { [weak self] ev in
            guard let posEv = ev as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            self?.seekNative(posSec: posEv.positionTime)
            return .success
        }
    }

    private func updateNowPlayingInfo() {
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: currentTitle,
            MPMediaItemPropertyArtist: currentArtist,
            MPMediaItemPropertyAlbumTitle: currentAlbum,
            MPMediaItemPropertyPlaybackDuration: currentDurationSec,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: currentPositionSec,
            MPNowPlayingInfoPropertyPlaybackRate: currentIsPlaying ? 1.0 : 0.0
        ]
        if let art = currentArtwork {
            info[MPMediaItemPropertyArtwork] = art
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    private func fetchArtworkAsync(_ urlStr: String) {
        guard let url = URL(string: urlStr) else { return }
        URLSession.shared.dataTask(with: url) { [weak self] data, _, _ in
            guard let self = self, let data = data, let img = UIImage(data: data), urlStr == self.currentImageUrl else { return }
            let art = MPMediaItemArtwork(boundsSize: img.size) { _ in img }
            DispatchQueue.main.async {
                if urlStr == self.currentImageUrl {
                    self.currentArtwork = art
                    self.updateNowPlayingInfo()
                }
            }
        }.resume()
    }

    func handleGoogleAuthDeepLink(_ url: URL) {
        if presentedViewController is SFSafariViewController {
            dismiss(animated: true)
        }
        guard let comps = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return }
        let items = comps.queryItems ?? []
        let q = Dictionary(uniqueKeysWithValues: items.compactMap { item in item.value.map { (item.name, $0) } })
        let uid = q["uid"] ?? ""
        let name = q["name"] ?? ""
        let email = q["email"] ?? ""
        let photo = q["photo"] ?? ""
        if !uid.isEmpty {
            let js = "if(window.__onGoogleAuthDeepLink) window.__onGoogleAuthDeepLink(\(jsQuote(uid)),\(jsQuote(name)),\(jsQuote(email)),\(jsQuote(photo)));"
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                self.evalJs(js)
            }
        }
    }

    private func jsQuote(_ s: String) -> String {
        if let d = try? JSONSerialization.data(withJSONObject: [s], options: []),
           let str = String(data: d, encoding: .utf8), str.count >= 2 {
            return String(str.dropFirst().dropLast())
        }
        return "\"\""
    }

    private func evalJs(_ js: String) {
        DispatchQueue.main.async {
            self.webView?.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    private func showToastBanner(_ msg: String) {
        DispatchQueue.main.async {
            let lbl = UILabel()
            lbl.text = msg
            lbl.textColor = .white
            lbl.backgroundColor = UIColor.black.withAlphaComponent(0.85)
            lbl.font = UIFont.systemFont(ofSize: 13, weight: .semibold)
            lbl.textAlignment = .center
            lbl.layer.cornerRadius = 16
            lbl.clipsToBounds = true
            lbl.numberOfLines = 2
            let maxW = self.view.bounds.width - 48
            let size = lbl.sizeThatFits(CGSize(width: maxW - 28, height: 80))
            lbl.frame = CGRect(
                x: (self.view.bounds.width - (size.width + 28)) / 2,
                y: self.view.bounds.height - 135,
                width: size.width + 28,
                height: size.height + 16
            )
            self.view.addSubview(lbl)
            UIView.animate(withDuration: 0.25, delay: 1.8, options: [], animations: {
                lbl.alpha = 0
            }) { _ in lbl.removeFromSuperview() }
        }
    }
}
