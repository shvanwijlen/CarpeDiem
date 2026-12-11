import SwiftUI
import WidgetKit

/// Older readings are shown as "--" so a long-gone value isn't mistaken for the
/// current one.
private let maxAge: TimeInterval = 3 * 60 * 60

struct BoatEntry: TimelineEntry {
    let date: Date
    let data: ComplicationData?
}

struct BoatProvider: TimelineProvider {
    private var sample: ComplicationData {
        ComplicationData(
            average: 18.4, minimum: 12.1, minimumName: "Voorin",
            soc: 82, houseVoltage: 13.1, windSpeed: 14, windDirection: 225,
            updatedAt: Date()
        )
    }

    func placeholder(in context: Context) -> BoatEntry {
        BoatEntry(date: Date(), data: sample)
    }

    func getSnapshot(in context: Context, completion: @escaping (BoatEntry) -> Void) {
        completion(BoatEntry(date: Date(), data: context.isPreview ? sample : current(at: Date())))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<BoatEntry>) -> Void) {
        let now = Date()
        let data = current(at: now)
        var entries = [BoatEntry(date: now, data: data)]
        // A second entry blanks the value once it gets too old.
        if let data {
            entries.append(BoatEntry(date: data.updatedAt.addingTimeInterval(maxAge), data: nil))
        }
        // The watch app asks for a reload whenever new values arrive.
        completion(Timeline(entries: entries, policy: .never))
    }

    private func current(at date: Date) -> ComplicationData? {
        guard let data = ComplicationData.load(),
              date.timeIntervalSince(data.updatedAt) < maxAge else { return nil }
        return data
    }
}

/// Same scale as the phone's Temps page.
private func tempColor(_ t: Double?) -> Color {
    guard let t else { return .gray }
    if t < 0 { return .red }
    if t <= 5 { return .cyan }
    if t > 35 { return .orange }
    return .green
}

/// Same scale as the phone's battery readouts.
private func batteryColor(_ pct: Double?) -> Color {
    guard let pct else { return .gray }
    return pct > 50 ? .green : pct > 20 ? .orange : .red
}

private func degrees(_ t: Double?) -> String {
    t.map { String(format: "%.1f°", $0) } ?? "--"
}

private func compassPoint(_ direction: Double?) -> String? {
    guard let direction else { return nil }
    let points = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    let index = Int((direction / 45).rounded()) % points.count
    return points[(index + points.count) % points.count]
}

private struct ComplicationView: View {
    @Environment(\.widgetFamily) private var family

    let title: String // short, for the small shapes
    let heading: String // for the rectangular shape
    let text: String
    let color: Color
    var detail: String? = nil

    var body: some View {
        content.containerBackground(.clear, for: .widget)
    }

    @ViewBuilder private var content: some View {
        switch family {
        case .accessoryInline:
            Text("\(title) \(text)")
        case .accessoryCorner:
            Text(text)
                .font(.system(.title3, design: .rounded).bold())
                .minimumScaleFactor(0.5)
                .foregroundStyle(color)
                .widgetAccentable()
                .widgetLabel(title)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 0) {
                Text(heading)
                    .font(.caption2.bold())
                    .foregroundStyle(.secondary)
                Text(text)
                    .font(.system(.title, design: .rounded).bold())
                    .foregroundStyle(color)
                    .widgetAccentable()
                if let detail {
                    Text(detail).font(.caption2).lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        default:
            ZStack {
                AccessoryWidgetBackground()
                VStack(spacing: 0) {
                    Text(title)
                        .font(.system(size: 10, weight: .bold))
                    Text(text)
                        .font(.system(size: 17, weight: .bold, design: .rounded))
                        .minimumScaleFactor(0.6)
                        .lineLimit(1)
                        .foregroundStyle(color)
                        .widgetAccentable()
                }
                .padding(.horizontal, 2)
            }
        }
    }
}

private let families: [WidgetFamily] = [
    .accessoryCircular, .accessoryCorner, .accessoryInline, .accessoryRectangular,
]

struct AverageTempWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "AverageTemp", provider: BoatProvider()) { entry in
            let value = entry.data?.average
            ComplicationView(title: "AVG", heading: "AVG TEMP", text: degrees(value), color: tempColor(value))
        }
        .configurationDisplayName("Average temp")
        .description("Average temperature on board.")
        .supportedFamilies(families)
    }
}

struct MinTempWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "MinTemp", provider: BoatProvider()) { entry in
            let value = entry.data?.minimum
            ComplicationView(title: "MIN", heading: "MIN TEMP", text: degrees(value), color: tempColor(value),
                             detail: entry.data?.minimumName)
        }
        .configurationDisplayName("Min temp")
        .description("Lowest temperature on board.")
        .supportedFamilies(families)
    }
}

struct BatteryWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Battery", provider: BoatProvider()) { entry in
            let soc = entry.data?.soc
            ComplicationView(title: "BATT", heading: "BATTERY",
                             text: soc.map { String(format: "%.0f%%", $0) } ?? "--",
                             color: batteryColor(soc))
        }
        .configurationDisplayName("Battery charge")
        .description("House battery state of charge.")
        .supportedFamilies(families)
    }
}

struct HouseVoltageWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "HouseVoltage", provider: BoatProvider()) { entry in
            ComplicationView(title: "HOUSE", heading: "HOUSE VOLTAGE",
                             text: entry.data?.houseVoltage.map { String(format: "%.1fV", $0) } ?? "--",
                             color: .primary)
        }
        .configurationDisplayName("House voltage")
        .description("House battery voltage.")
        .supportedFamilies(families)
    }
}

struct WindWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "Wind", provider: BoatProvider()) { entry in
            let from = compassPoint(entry.data?.windDirection)
            ComplicationView(title: from ?? "WIND", heading: "WIND km/h",
                             text: entry.data?.windSpeed.map { String(format: "%.0f", $0) } ?? "--",
                             color: .cyan,
                             detail: from.map { "from \($0)" })
        }
        .configurationDisplayName("Wind")
        .description("Wind speed (km/h) and true direction.")
        .supportedFamilies(families)
    }
}

@main
struct CarpeDiemWidgets: WidgetBundle {
    var body: some Widget {
        AverageTempWidget()
        MinTempWidget()
        BatteryWidget()
        HouseVoltageWidget()
        WindWidget()
    }
}
