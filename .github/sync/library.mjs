import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read = path => readFileSync(path, 'utf8');
const source = read('proxy/static/playlist-cloud-refresh.js');
const {updatePlaylist} = await import('data:text/javascript;base64,' +
  Buffer.from(source.replace("import.meta.url", JSON.stringify(import.meta.url)) + '\nexport {updatePlaylist};').toString('base64'));
const label = '☁️ 测试';
const data = {pages:[{tracks:[{id:'1', title:label, filename:label},
                             {id:'2', title:label}, {id:'3',title:'本地'}]}]};
const result = updatePlaylist(data,'1');
assert.equal(result.pages[0].tracks[0].title, '测试');
assert.equal(result.pages[0].tracks[0].filename, '测试');
assert.equal(result.pages[0].tracks[1].title, label);
assert.equal(data.pages[0].tracks[0].title, label);
assert.equal(updatePlaylist(data,'3'),data);
assert.equal(updatePlaylist(data,'unknown'),data);
const html = read('webui-service/static/index.html');
for (const marker of ['library-folder-control','page-playlist-downloads','page-playlist-download-tasks','sidebar-order-save'])
  assert.ok(html.includes(marker),marker);
for (const marker of ['loadPlaylistDownloadTasks','renderPlaylistTaskRecent','savePlaylistDownloads','moveSidebarOrder','pickNasDirectory'])
  assert.ok(read('webui-service/static/app.js').includes(marker),marker);
assert.match(read('webui-service/static/style.css'), /\.library-folder-control\s*\{[^}]*display:\s*flex/);
