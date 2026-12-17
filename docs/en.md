# Firestorm Simplified Chinese

Unofficial community localization for Firestorm Release x64 7.2.5.81788 on Windows. This local beta adds a separate zh-CN option. English and Traditional Chinese remain available.

Extract the entire matching ZIP, exit Firestorm and open **Firestorm-zh-CN.cmd**. Check the path and version. Choose **1** to install, select Simplified Chinese in Preferences → General → Language and restart. To restore, switch to English or system default first, exit the viewer and choose **2** in the matching installer. Backups remain under .fszh-backups in the viewer directory.

Contributors can edit translation values under data/catalog. Preserve placeholders and control names. With Python 3.12 and the packages in requirements.txt, run `python -m fszh check`, then `python -m fszh build`. No viewer, account or API key is required to build. Automated suggestions are optional, paid and explicitly enabled.

The translations include machine-generated content. A previous test build crashed after a group invitation. The cause remains unknown. This candidate preserves variable-only notification bodies and awaits in-viewer testing. See [provenance and distribution status](../NOTICE.md).
