import SwiftUI

struct ContentView: View {
    @EnvironmentObject var model: WatchModel

    var body: some View {
        TabView {
            NavigationStack {
                PowerView()
            }
            NavigationStack {
                TemperaturesView()
            }
            NavigationStack {
                DashboardView()
            }
            NavigationStack {
                AttitudeView()
            }
        }
        .tabViewStyle(.page)
    }
}

private struct StatusDot: View {
    let status: String

    var color: Color {
        switch status {
        case "live": return .green
        case "stale", "demo": return .orange
        case "offline": return .red
        default: return .gray
        }
    }

    var body: some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 7, height: 7)
            Text(status.uppercased())
                .font(.caption2.bold())
        }
    }
}

private struct DashboardView: View {
    @EnvironmentObject var model: WatchModel

    var body: some View {
        ScrollView {
            VStack(spacing: 10) {
                StatusDot(status: model.status)
                HStack(alignment: .top) {
                    Metric(title: "COURSE", value: model.course.map { String(format: "%.0f°", $0) } ?? "--")
                    Metric(title: "SOG", value: model.speed.map { String(format: "%.1f", $0) } ?? "--")
                }
                HStack(alignment: .top) {
                    Metric(title: "TRUE WIND", value: model.trueWind.map { String(format: "%.0f°", $0) } ?? "--")
                    Metric(title: "REL WIND", value: model.relativeWind.map { String(format: "%.0f°", $0) } ?? "--")
                }
            }
            .padding(.vertical, 4)
        }
        .navigationTitle("COURSE")
    }
}

private struct PowerView: View {
    @EnvironmentObject var model: WatchModel

    var body: some View {
        ScrollView {
            VStack(spacing: 10) {
                Metric(title: "BATTERY", value: model.soc.map { String(format: "%.0f%%", $0) } ?? "--")
                Metric(title: "HOUSE", value: model.houseVoltage.map { String(format: "%.1fV", $0) } ?? "--")
                Metric(title: "STARTER", value: model.starterVoltage.map { String(format: "%.1fV", $0) } ?? "--")
            }
            .padding(.vertical, 4)
        }
        .navigationTitle("POWER")
    }
}

private struct AttitudeView: View {
    @EnvironmentObject var model: WatchModel

    var body: some View {
        ScrollView {
            VStack(spacing: 12) {
                StabilityRow(title: "ROLL", value: model.roll, positive: "STARBOARD", negative: "PORT")
                StabilityRow(title: "PITCH", value: model.pitch, positive: "BOW UP", negative: "BOW DOWN")
                Text(model.imuCalibration.map { "IMU CALIBRATION \($0)/3" } ?? "IMU CALIBRATION --")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("STABILITY")
    }
}

private struct StabilityRow: View {
    let title: String
    let value: Double?
    let positive: String
    let negative: String

    var body: some View {
        let degrees = value.map { abs($0) } ?? nil
        let side = value == nil ? "--" : abs(value!) < 0.05 ? "LEVEL" : value! > 0 ? positive : negative

        return VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2.bold()).foregroundStyle(.secondary)
            Text(degrees.map { String(format: "%.1f°", $0) } ?? "--")
                .font(.title2.monospacedDigit().bold())
            Text(side).font(.caption2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(8)
        .background(.ultraThinMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

private struct TemperaturesView: View {
    @EnvironmentObject var model: WatchModel

    /// Mean of the sensors that currently have a reading, leaving out the
    /// ones flagged inAverage == false (the console sensor).
    private var average: Double? {
        let values = model.temperatures.filter { $0.inAverage }.compactMap { $0.temperature }
        return values.isEmpty ? nil : values.reduce(0, +) / Double(values.count)
    }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                VStack(spacing: 0) {
                    Text("AVERAGE")
                        .font(.headline)
                        .foregroundStyle(.secondary)
                    Text(average.map { String(format: "%.1f°", $0) } ?? "--")
                        .font(.system(size: 100, weight: .bold, design: .rounded).monospacedDigit())
                        .minimumScaleFactor(0.3)
                        .lineLimit(1)
                }
                .padding(.top, 44)
                .frame(maxWidth: .infinity)
                .containerRelativeFrame(.vertical)

                ForEach(model.temperatures) { item in
                    TempBlock(item: item)
                        .containerRelativeFrame(.vertical)
                }
            }
            .scrollTargetLayout()
        }
        .scrollTargetBehavior(.paging)
        .navigationTitle("TEMPS")
    }
}

/// One sensor per screen.
private struct TempBlock: View {
    let item: WatchTemperature

    var body: some View {
        VStack(spacing: 0) {
            Text(item.name.uppercased())
                .font(.headline)
                .foregroundStyle(.secondary)
                .minimumScaleFactor(0.6)
                .lineLimit(1)
            Text(item.temperature.map { String(format: "%.1f°", $0) } ?? "--")
                .font(.system(size: 84, weight: .bold, design: .rounded).monospacedDigit())
                .minimumScaleFactor(0.3)
                .lineLimit(1)
            if let humidity = item.humidity {
                Text(String(format: "%.0f%% RH", humidity))
                    .font(.system(size: 34, weight: .semibold, design: .rounded).monospacedDigit())
                    .foregroundStyle(.cyan)
            }
        }
        .padding(.top, 44)
        .frame(maxWidth: .infinity)
    }
}

private struct Metric: View {
    let title: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.caption2.bold())
                .foregroundStyle(.secondary)
            Text(value)
                .font(.title3.monospacedDigit().bold())
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(7)
        .background(.ultraThinMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}
