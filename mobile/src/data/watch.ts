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
}

export function buildWatchPayload(input: WatchPayloadInput) {
  const { data, status, lastUpdated, timestamp } = input;
  const temperatures: WatchTemperature[] = [
    ['Cabin', 'Kajuit'],
    ['Master', 'Master Bedroom'],
    ['Engine', 'Engine Room'],
    ['Tank PS', 'Watertank PS'],
    ['Elec bay', 'sparkfun_elec_bay_temperature'],
  ].map(([name, key]) => {
    const temperature = num(data, key.endsWith('temperature') ? key : `${key} Temp`);
    const humidity = key.includes('Bedroom') || key.includes('Kajuit') || key.includes('Engine Room') || key.includes('Watertank')
      ? num(data, `${key} Humidity`)
      : null;
    return {
      name,
      ...(temperature === null ? {} : { temperature }),
      ...(humidity === null ? {} : { humidity }),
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
