const path = require('node:path');
const { withXcodeProject } = require('@expo/config-plugins');

function unquote(value) {
  return typeof value === 'string' ? value.replace(/^"(.*)"$/, '$1') : '';
}

module.exports = function withWatchTargetSigning(config) {
  return withXcodeProject(config, (config) => {
    const teamId = config.ios?.appleTeamId;
    if (!teamId) {
      throw new Error('Set expo.ios.appleTeamId to sign the Carpe Diem Watch app.');
    }

    const project = config.modResults;
    const objects = project.hash.project.objects;
    const targets = project.pbxNativeTargetSection();
    const watchTarget = Object.keys(targets)
      .filter((key) => !key.endsWith('_comment'))
      .map((key) => targets[key])
      .find((target) => unquote(target.name) === 'CarpeDiemWatch');

    if (!watchTarget) {
      throw new Error('Could not find the generated CarpeDiemWatch Xcode target.');
    }

    const configurationList = objects.XCConfigurationList[watchTarget.buildConfigurationList];
    const configurations = project.pbxXCBuildConfigurationSection();
    for (const reference of configurationList.buildConfigurations) {
      const buildConfiguration = configurations[reference.value];
      buildConfiguration.buildSettings.DEVELOPMENT_TEAM = teamId;
    }

    const buildFiles = objects.PBXBuildFile;
    const fileReferences = objects.PBXFileReference;
    for (const phaseReference of watchTarget.buildPhases) {
      const phase = objects.PBXResourcesBuildPhase[phaseReference.value];
      if (!phase) continue;

      phase.files = phase.files.filter((fileReference) => {
        const buildFile = buildFiles[fileReference.value];
        const file = buildFile && fileReferences[buildFile.fileRef];
        const filePath = unquote(file?.path || file?.name);
        if (path.basename(filePath) !== 'Info.plist') return true;

        delete buildFiles[fileReference.value];
        delete buildFiles[`${fileReference.value}_comment`];
        return false;
      });
    }

    return config;
  });
};
