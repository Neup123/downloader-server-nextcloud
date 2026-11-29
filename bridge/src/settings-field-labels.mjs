import {t} from './download-labels.mjs';

/** Shared native form and reconciliation labels. Internal field IDs remain unchanged. */
export function settingLabel(field) {
  switch(field) {
    case 'destination_folder': return t('downloader_bridge', 'Default Files folder');
    case 'destination_routes.video': return t('downloader_bridge', 'Video folder');
    case 'destination_routes.audio': return t('downloader_bridge', 'Audio folder');
    case 'destination_routes.images': return t('downloader_bridge', 'Images / galleries folder');
    case 'destination_routes.manga': return t('downloader_bridge', 'Manga / comics folder');
    case 'destination_routes.direct': return t('downloader_bridge', 'Direct files folder');
    case 'destination_routes.torrent': return t('downloader_bridge', 'Torrents folder');
    case 'existing_file_behavior': return t('downloader_bridge', 'Existing-file behaviour');
    case 'header_indicator_visibility': return t('downloader_bridge', 'Header indicator visibility');
    case 'dropdown_content': return t('downloader_bridge', 'Dropdown content');
    case 'default_video_quality': return t('downloader_bridge', 'Default video quality');
    case 'default_audio_quality': return t('downloader_bridge', 'Default audio quality');
    case 'app_password': return t('downloader_bridge', 'Dedicated Files password');
    case 'notify_finished': return t('downloader_bridge', 'Notify me when a download finishes');
    case 'notify_failed': return t('downloader_bridge', 'Notify me if a download fails');
    case 'engine_settings': return t('downloader_bridge', 'Engine settings JSON');
    default: return field;
  }
}
