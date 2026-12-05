import Foundation
import WatchConnectivity

struct WatchTemperature: Identifiable {
    let id: String
    let name: String
    let temperature: Double?
    let humidity: Double?
    let inAverage: Bool
}

final class WatchModel: NSObject, ObservableObject, WCSessionDelegate {
    @Published var status = "connecting"
    @Published var timestamp: Double = 0
    @Published var course: Double?
    @Published var speed: Double?
    @Published var trueWind: Double?
    @Published var relativeWind: Double?
    @Published var soc: Double?
    @Published var houseVoltage: Double?
    @Published var starterVoltage: Double?
    @Published var roll: Double?
    @Published var pitch: Double?
    @Published var imuCalibration: Double?
    @Published var temperatures: [WatchTemperature] = []

    override init() {
        super.init()
        if WCSession.isSupported() {
            WCSession.default.delegate = self
            WCSession.default.activate()
        }
    }

    func session(_ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?) {
        apply(context: session.receivedApplicationContext)
    }

    func session(_ session: WCSession,
                 didReceiveApplicationContext applicationContext: [String : Any]) {
        DispatchQueue.main.async {
            self.apply(context: applicationContext)
        }
    }

    private func apply(context: [String: Any]) {
        guard !context.isEmpty else { return }
        status = context["status"] as? String ?? "offline"
        timestamp = context["timestamp"] as? Double ?? 0
        course = context["course"] as? Double
        speed = context["speed"] as? Double
        trueWind = context["trueWind"] as? Double
        relativeWind = context["relativeWind"] as? Double
        soc = context["soc"] as? Double
        houseVoltage = context["houseVoltage"] as? Double
        starterVoltage = context["starterVoltage"] as? Double
        roll = context["roll"] as? Double
        pitch = context["pitch"] as? Double
        imuCalibration = context["imuCalibration"] as? Double

        if let items = context["temperatures"] as? [[String: Any]] {
            temperatures = items.compactMap { item in
                guard let name = item["name"] as? String else { return nil }
                return WatchTemperature(
                    id: name,
                    name: name,
                    temperature: item["temperature"] as? Double,
                    humidity: item["humidity"] as? Double,
                    inAverage: item["inAverage"] as? Bool ?? true
                )
            }
        }
    }
}
