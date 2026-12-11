import Foundation

/// What the watch app hands to its complications. Compiled into both the watch
/// app and the widget extension (see plugins/withWatchComplications.js); they
/// share it through an App Group, since the extension is a separate process.
struct ComplicationData: Codable, Equatable {
    var average: Double?
    var minimum: Double?
    var minimumName: String?
    /// Battery state of charge, percent.
    var soc: Double?
    var houseVoltage: Double?
    /// km/h
    var windSpeed: Double?
    /// True direction the wind comes from, degrees.
    var windDirection: Double?
    /// When the boat reported these values.
    var updatedAt: Date

    private static let appGroup = "group.com.vanwijlen.carpediem"
    private static let key = "complicationData"

    static func load() -> ComplicationData? {
        guard let raw = UserDefaults(suiteName: appGroup)?.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(ComplicationData.self, from: raw)
    }

    func save() {
        guard let raw = try? JSONEncoder().encode(self) else { return }
        UserDefaults(suiteName: Self.appGroup)?.set(raw, forKey: Self.key)
    }
}
