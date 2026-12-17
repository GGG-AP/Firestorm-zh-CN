# Firestorm Simplified Chinese

A community language pack for Firestorm Release x64 on Windows. It adds a separate zh-CN option alongside English and Traditional Chinese. The reference build is 7.2.5.81788. Other versions may work if their XUI resources and language registration are compatible.

Exit the viewer, extract the entire player ZIP, open **Firestorm-zh-CN.cmd** and confirm the installation path. Choose **1**, select **简体中文 (Simplified Chinese)** under Preferences → General → Language, then restart. Run **1** again after a viewer update, especially if the option disappears. The installer compares translations with the installed English controls. Missing or incompatible text can fall back to English.

You may edit translations in `skins/default/xui/zh-CN/`. Leave `.fszh-base` untouched. Run **1** before restarting to check compatibility and keep valid personal edits. To uninstall, switch to English or system default, exit and choose **2**. The previous directory and affected configuration files are kept under `.fszh-backups/`. Save your edits outside the viewer before reinstalling it.

With Python 3.12 and the dependencies in requirements.txt, run `python -m fszh check` and `python -m fszh build`. Use `python -m fszh update --viewer "D:\Games\Firestorm"` for an offline migration and candidate ZIP. Only `--send` enables paid API calls. Mark manually verified translations with `"reviewed": true`. Changed source text keeps the previous human translation for review.

This local beta contains machine translations. Installation, removal, repair and language persistence were tested on Windows with 7.2.5.81788. The welcome page also displays web content outside the language pack. A prior pilot crashed after a group invitation. The cause remains unknown. See [provenance and distribution status](../NOTICE.md).
