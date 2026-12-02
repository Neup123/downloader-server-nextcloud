<?php
declare(strict_types=1);

namespace OCA\DownloaderBridge\Activity;

use OCP\Activity\IEvent;
use OCP\Activity\IProvider;
use OCP\Activity\Exceptions\UnknownActivityException;
use OCP\IURLGenerator;
use OCP\L10N\IFactory;

/**
 * Formats stored Activity records. This bridge does not download anything.
 */
final class Provider implements IProvider {
    public function __construct(private IURLGenerator $urls, private IFactory $l10nFactory) {}

    public function parse($language, IEvent $event, ?IEvent $previousEvent = null) {
        if ($event->getApp() !== 'downloader_bridge'
            || $event->getType() !== 'downloader_bridge_download') {
            throw new UnknownActivityException();
        }
        $l10n = $this->l10nFactory->get('downloader_bridge', $language);
        $params = $event->getSubjectParameters();
        $title = mb_substr(is_string($params['title'] ?? null) ? $params['title'] : $l10n->t('Download'), 0, 180);
        $label = match ($event->getSubject()) {
            'download_completed' => $l10n->t('Download completed: %s', [$title]),
            'download_failed' => $l10n->t('Download failed: %s', [$title]),
            'download_cancelled' => $l10n->t('Download cancelled: %s', [$title]),
            default => $l10n->t('Download updated: %s', [$title]),
        };
        $event->setParsedSubject($label);
        $event->setLink($this->urls->getAbsoluteURL(
            '/apps/downloader_bridge/library?job='
            . rawurlencode((string)$event->getObjectId()),
        ));
        $event->setIcon($this->urls->imagePath('core', 'actions/download.svg'));
        return $event;
    }
}
