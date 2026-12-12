import Constants from 'expo-constants';

/** App version from app.json ("version"), e.g. "1.5.2". */
export const APP_VERSION: string = Constants.expoConfig?.version ?? '?';

/** iOS build number (CFBundleVersion) of the installed binary; null on web / Expo Go / Android. */
const BUILD: string | null = Constants.platform?.ios?.buildNumber ?? null;

/** "v1.5.2" or "v1.5.2 (build 14)". */
export const VERSION_LABEL = `v${APP_VERSION}${BUILD ? ` (build ${BUILD})` : ''}`;
