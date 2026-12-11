import SwiftUI
import WidgetKit

/// Older readings are shown as "--" so a long-gone value isn't mistaken for the
/// current one.
private let maxAge: TimeInterval = 3 * 60 * 60

struct TempEntry: TimelineEntry {
    let date: Date
    let data: ComplicationData?
}

struct TempProvider: TimelineProvider {
    private var sample: ComplicationData {
        ComplicationData(average: 18.4, minimum: 12.1, minimumName: "Voorin", updatedAt: Date())
    }

    func placeholder(in context: Context) -> TempEntry {
        TempEntry(date: Date(), data: sample)
    }

    func getSnapshot(in context: Context, completion: @escaping (TempEntry) -> Void) {
        completion(TempEntry(date: Date(), data: context.isPreview ? sample : current(at: Date())))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<TempEntry>) -> Void) {
        let now = Date()
        let data = current(at: now)
        var entries = [TempEntry(date: now, data: data)]
        // A second entry blanks the value once it gets too old.
        if let data {
            entries.append(TempEntry(date: data.updatedAt.addingTimeInterval(maxAge), data: nil))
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

private struct TempComplicationView: View {
    @Environment(\.widgetFamily) private var family

    let title: String // "AVG" or "MIN"
    let value: Double?
    let detail: String?

    private var text: String {
        value.map { String(format: "%.1f°", $0) } ?? "--"
    }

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
                .foregroundStyle(tempColor(value))
                .widgetAccentable()
                .widgetLabel(title)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 0) {
                Text("\(title) TEMP")
                    .font(.caption2.bold())
                    .foregroundStyle(.secondary)
                Text(text)
                    .font(.system(.title, design: .rounded).bold())
                    .foregroundStyle(tempColor(value))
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
                        .foregroundStyle(tempColor(value))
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
        StaticConfiguration(kind: "AverageTemp", provider: TempProvider()) { entry in
            TempComplicationView(title: "AVG", value: entry.data?.average, detail: nil)
        }
        .configurationDisplayName("Average temp")
        .description("Average temperature on board.")
        .supportedFamilies(families)
    }
}

struct MinTempWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "MinTemp", provider: TempProvider()) { entry in
            TempComplicationView(title: "MIN", value: entry.data?.minimum, detail: entry.data?.minimumName)
        }
        .configurationDisplayName("Min temp")
        .description("Lowest temperature on board.")
        .supportedFamilies(families)
    }
}

@main
struct CarpeDiemWidgets: WidgetBundle {
    var body: some Widget {
        AverageTempWidget()
        MinTempWidget()
    }
}
