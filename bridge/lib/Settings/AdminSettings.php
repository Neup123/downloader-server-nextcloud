<?php
declare(strict_types=1);

namespace OCA\DownloaderBridge\Settings;

use OCA\DownloaderBridge\AppInfo\Application;
use OCP\AppFramework\Http\TemplateResponse;
use OCP\IGroupManager;
use OCP\IUserSession;
use OCP\Settings\ISettings;
use OCP\Util;

/** Native administration section; actual grants use the signed ExApp API. */
final class AdminSettings implements ISettings {
    public function __construct(
        private IGroupManager $groupManager,
        private IUserSession $userSession,
    ) {}

    public function getForm(): TemplateResponse {
        $uid = $this->userSession->getUser()?->getUID() ?? '';
        $authorized = $uid !== '' && $this->groupManager->isAdmin($uid);
        if ($authorized) {
            Util::addTranslations(Application::APP_ID);
            Util::addScript(Application::APP_ID, 'settings');
        }
        return new TemplateResponse(Application::APP_ID, 'admin', ['authorized' => $authorized], '');
    }

    public function getSection(): string {
        return 'downloader';
    }

    public function getPriority(): int {
        return 10;
    }
}
