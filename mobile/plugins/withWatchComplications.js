const fs = require('node:fs');
const path = require('node:path');
const { withXcodeProject } = require('@expo/config-plugins');

// Adds the WidgetKit extension holding the watch complications, embedded in the
// watch app. List this plugin BEFORE the watch plugins in app.json: Xcode mods
// run in reverse order, and the watch target has to exist first.
const WATCH = 'CarpeDiemWatch';
const NAME = 'CarpeDiemWidgets';
const APP_GROUP = 'group.com.vanwijlen.carpediem';

const ENTITLEMENTS = `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>com.apple.security.application-groups</key>
	<array>
		<string>${APP_GROUP}</string>
	</array>
</dict>
</plist>
`;

const unquote = (value) => (typeof value === 'string' ? value.replace(/^"(.*)"$/, '$1') : '');

function findTarget(project, name) {
  const targets = project.pbxNativeTargetSection();
  const uuid = Object.keys(targets)
    .filter((key) => !key.endsWith('_comment'))
    .find((key) => unquote(targets[key].name) === name);
  if (!uuid) throw new Error(`Could not find the ${name} Xcode target.`);
  return { uuid, target: targets[uuid] };
}

function configurationsOf(project, target) {
  const list = project.hash.project.objects.XCConfigurationList[target.buildConfigurationList];
  const all = project.pbxXCBuildConfigurationSection();
  return list.buildConfigurations.map((reference) => all[reference.value]);
}

module.exports = function withWatchComplications(config) {
  return withXcodeProject(config, (config) => {
    const project = config.modResults;
    const { projectRoot, platformProjectRoot } = config.modRequest;
    const watch = findTarget(project, WATCH);
    const bundleId = `${config.ios.bundleIdentifier}.watchkitapp.widgets`;

    const dir = path.join(platformProjectRoot, NAME);
    fs.cpSync(path.join(projectRoot, 'watchos', NAME), dir, { recursive: true });
    fs.copyFileSync(
      path.join(projectRoot, 'watchos', WATCH, 'ComplicationData.swift'),
      path.join(dir, 'ComplicationData.swift'),
    );
    fs.writeFileSync(path.join(dir, `${NAME}.entitlements`), ENTITLEMENTS);
    fs.writeFileSync(path.join(platformProjectRoot, WATCH, `${WATCH}.entitlements`), ENTITLEMENTS);

    const sources = [`${NAME}/${NAME}.swift`, `${NAME}/ComplicationData.swift`];
    const group = project.addPbxGroup(sources, NAME, NAME);
    delete group.pbxGroup.path; // the file paths already include the folder
    const mainGroup = project.getFirstProject().firstProject.mainGroup;
    project.addToPbxGroup(group.uuid, mainGroup);

    // addTarget() embeds an app extension in the iPhone app. This one belongs in
    // the watch app, so put the iPhone target back the way it was.
    const phone = project.getFirstTarget().firstTarget;
    const phonePhases = [...phone.buildPhases];
    const phoneDependencies = [...phone.dependencies];
    const widget = project.addTarget(NAME, 'app_extension', NAME, bundleId);
    for (const phase of phone.buildPhases.filter((p) => !phonePhases.includes(p))) {
      delete project.hash.project.objects.PBXCopyFilesBuildPhase[phase.value];
      delete project.hash.project.objects.PBXCopyFilesBuildPhase[`${phase.value}_comment`];
    }
    phone.buildPhases = phonePhases;
    phone.dependencies = phoneDependencies;

    project.addBuildPhase(sources, 'PBXSourcesBuildPhase', 'Sources', widget.uuid);
    project.addBuildPhase(
      [`${NAME}.appex`], 'PBXCopyFilesBuildPhase', 'Embed Foundation Extensions', watch.uuid, 'app_extension',
    );
    project.addTargetDependency(watch.uuid, [widget.uuid]);

    for (const { buildSettings } of configurationsOf(project, widget.pbxNativeTarget)) {
      Object.assign(buildSettings, {
        APPLICATION_EXTENSION_API_ONLY: 'YES',
        CLANG_ENABLE_MODULES: 'YES',
        CODE_SIGN_ENTITLEMENTS: `"${NAME}/${NAME}.entitlements"`,
        CODE_SIGN_STYLE: 'Automatic',
        CURRENT_PROJECT_VERSION: '1',
        DEVELOPMENT_TEAM: config.ios.appleTeamId,
        INFOPLIST_FILE: `"${NAME}/Info.plist"`,
        MARKETING_VERSION: '1.0',
        SDKROOT: 'watchos',
        SWIFT_VERSION: '5.0',
        TARGETED_DEVICE_FAMILY: '4',
        WATCHOS_DEPLOYMENT_TARGET: '"10.0"',
      });
    }
    for (const { buildSettings } of configurationsOf(project, watch.target)) {
      buildSettings.CODE_SIGN_ENTITLEMENTS = `"${WATCH}/${WATCH}.entitlements"`;
    }

    return config;
  });
};
