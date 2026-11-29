<?php
declare(strict_types=1);

namespace OCA\DownloaderBridge\Search;

use OCP\Config\IUserConfig;
use OCP\IAppConfig;
use OCP\IL10N;
use OCP\IGroupManager;
use OCP\IUser;
use OCP\IURLGenerator;
use OCP\Search\IProvider;
use OCP\Search\ISearchQuery;
use OCP\Search\SearchResult;
use OCP\Search\SearchResultEntry;

/**
 * Native unified-search UI adapter. It reads current-user metadata only.
 * No downloading, WebDAV, file access or core API token is present in PHP.
 * Nextcloud's existing Files search handles delivered file contents/names.
 */
final class DownloadsProvider implements IProvider {
    private const APP = 'downloader-server-nextcloud';

    public function __construct(
        private IUserConfig $userConfig,
        private IAppConfig $appConfig,
        private IGroupManager $groupManager,
        private IURLGenerator $urlGenerator,
        private IL10N $l10n,
    ) {
    }

    public function getId(): string {
        return 'downloader_bridge_jobs';
    }

    public function getName(): string {
        return $this->l10n->t('Downloads');
    }

    public function getOrder(string $route, array $routeParameters): ?int {
        return 40;
    }

    public function search(IUser $user, ISearchQuery $query): SearchResult {
        $uid = $user->getUID();
        if (!$this->entitled($uid)) {
            return SearchResult::complete($this->getName(), []);
        }
        // The AppAPI preferences_ex interface writes lazy user config under
        // the ExApp ID using Nextcloud's standard IUserConfig storage.
        $json = $this->userConfig->getValueString(
            $uid, self::APP, 'download_search_index', '[]', lazy: true,
        );
        $items = json_decode($json, true);
        if (!is_array($items)) {
            return SearchResult::complete($this->getName(), []);
        }
        $term = trim($query->getTerm());
        if ($term === '') {
            return SearchResult::complete($this->getName(), []);
        }
        $limit = max(1, min(50, $query->getLimit()));
        $results = [];
        foreach ($items as $item) {
            if (!is_array($item) || !is_string($item['id'] ?? null)) {
                continue;
            }
            $title = (string)($item['title'] ?? $this->l10n->t('Download'));
            $status = (string)($item['status'] ?? '');
            $engine = (string)($item['engine'] ?? '');
            $filenames = array_filter($item['files'] ?? [], 'is_string');
            $statusLabel = $this->statusLabel($status);
            $haystack = implode(' ', [$title, $status, $statusLabel, $engine, ...$filenames]);
            if (mb_stripos($haystack, $term) === false) {
                continue;
            }
            $filename = count($filenames) > 0 ? implode(', ', array_slice($filenames, 0, 2)) : $title;
            $subline = trim($statusLabel . ' · ' . $engine . ' · ' . $filename);
            $route = '/apps/downloader_bridge/library?job='
                . rawurlencode($item['id']);
            $url = $this->urlGenerator->getAbsoluteURL($route);
            $results[] = new SearchResultEntry(
                '', $filename, mb_substr($subline, 0, 250), $url, 'icon-download',
            );
            if (count($results) >= $limit) {
                break;
            }
        }
        return SearchResult::complete($this->getName(), $results);
    }

    /** Metadata-only labels: completion here does not certify verified delivery. */
    private function statusLabel(string $status): string {
        return match ($status) {
            'cancelled' => $this->l10n->t('Cancelled'),
            'completed' => $this->l10n->t('Completed'),
            'delivering' => $this->l10n->t('Delivering to your destination'),
            'downloading' => $this->l10n->t('Downloading'),
            'extracting' => $this->l10n->t('Extracting'),
            'failed' => $this->l10n->t('Download failed'),
            'paused' => $this->l10n->t('Paused'),
            'post-processing' => $this->l10n->t('Post-processing'),
            'queued' => $this->l10n->t('Queued'),
            'skipped' => $this->l10n->t('Skipped'),
            'starting' => $this->l10n->t('Starting'),
            '' => $this->l10n->t('Pending'),
            default => $this->l10n->t('Unknown status: %s', [$status]),
        };
    }

    private function entitled(string $uid): bool {
        if ($uid === '') {
            return false;
        }
        $users = $this->ids($this->appConfig->getValueString(self::APP, 'allowed_users', '', lazy: true));
        if (in_array($uid, $users, true)) {
            return true;
        }
        foreach ($this->ids($this->appConfig->getValueString(self::APP, 'allowed_groups', '', lazy: true)) as $group) {
            if ($this->groupManager->isInGroup($uid, $group)) {
                return true;
            }
        }
        return false;
    }

    /** @return string[] */
    private function ids(string $value): array {
        return array_values(array_filter(
            array_map('trim', preg_split('/[,\r\n]+/', $value) ?: []),
            static fn (string $part): bool => $part !== '',
        ));
    }
}
