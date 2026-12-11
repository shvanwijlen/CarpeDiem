import { num } from './format';
import type { CarpeData, ConnectionStatus } from './types';

export interface WatchPayloadInput {
  data: CarpeData;
  status: ConnectionStatus;
  lastUpdated: number | null;
  timestamp: number;
}

export interface WatchTemperature {
  name: string;
  temperature?: number;
  humidity?: number;
  // false = shown on the watch but left out of the "average" screen.
  inAverage?: false;
}

interface WatchSensor {
  name: string;
  temp: string; // display_data field
  humidity?: string; // display_data field
  inAverage?: false;
}

// Same 13 sensors, same order as the phone's TempsScreen.
const WATCH_SENSORS: WatchSensor[] = [
  { name: 'Master Bedroom', temp: 'Master Bedroom Temp', humidity: 'Master Bedroom Humidity' },
  { name: 'Kajuit', temp: 'Kajuit Temp', humidity: 'Kajuit Humidity' },
  { name: 'Voorin', temp: 'Voorin Temp', humidity: 'Voorin Humidity' },
  { name: 'Washcabin', temp: 'P RHT 900F0A Temp', humidity: 'P RHT 900F0A Humidity' },
  { name: 'Toilet', temp: 'Toilet Temp', humidity: 'Toilet Humidity' },
  { name: 'Engine Room', temp: 'Engine Room Temp', humidity: 'Engine Room Humidity' },
  { name: 'Watertank SB', temp: 'Watertank SB Temp', humidity: 'Watertank SB Humidity' },
  { name: 'Watertank PS', temp: 'Watertank PS Temp', humidity: 'Watertank PS Humidity' },
  { name: 'Console', temp: 'RuuviConsoleTemp', humidity: 'RuuviConsoleHumidity', inAverage: false },
  { name: 'Ruuvi Tank PS', temp: 'RuuviWatertankPSTemp', humidity: 'RuuviWatertankPSHumidity' },
  { name: 'Elec Bay', temp: 'sparkfun_elec_bay_temperature', humidity: 'sparkfun_elec_bay_humidity' },
  { name: 'Elec Bay Probe', temp: 'Electronics bay (C)' },
  { name: 'Engine Probe', temp: 'Engine room (C)' },
];

export function buildWatchPayload(input: WatchPayloadInput) {
  const { data, status, lastUpdated, timestamp } = input;
  const temperatures: WatchTemperature[] = WATCH_SENSORS.map((s) => {
    const temperature = num(data, s.temp);
    const humidity = s.humidity ? num(data, s.humidity) : null;
    return {
      name: s.name,
      ...(temperature === null ? {} : { temperature }),
      ...(humidity === null ? {} : { humidity }),
      ...(s.inAverage === false ? { inAverage: false as const } : {}),
    };
  });

  const payload: Record<string, unknown> = {
    status,
    timestamp,
    temperatures,
  };

  const optionalValues = {
    boatReportedAt: lastUpdated,
    course: num(data, 'Course'),
    speed: num(data, 'Speed'),
    trueWind: num(data, 'WindspeedCalculatedRecalibrated'),
    relativeWind: num(data, 'WindspeedCalculatedAsExperienced'),
    windSpeed: num(data, 'BresserWindAverageSpeed'), // km/h
    soc: num(data, 'Battery SOC (%)'),
    houseVoltage: num(data, 'Battery0 Voltage (V)'),
    starterVoltage: num(data, 'Starter battery (V)'),
    roll: num(data, 'Roll'),
    pitch: num(data, 'Pitch'),
    imuCalibration: num(data, 'ImuCalibration'),
  };
  for (const [key, value] of Object.entries(optionalValues)) {
    if (value !== null) payload[key] = value;
  }
  return payload;
}
