"""Only send fixed text and a link to a run in this repository."""
import hashlib
import hmac
import json
import os
import re
import time
import urllib.request

REPO = 'Asnnn-dev/fnos_music_ext'
WORKFLOWS = {
    'upstream.yml': '自动合并检查',
    'ci.yml': '测试或发布',
    'release.yml': '正式发布',
    'notify-release.yml': 'NAS 更新通知',
}
FAILURES = {'failure', 'timed_out', 'startup_failure', 'action_required'}


def phase(path, failed):
    if path == 'upstream.yml':
        if 'promote' in failed:
            return '合并或触发发布'
        if 'verify' in failed:
            return '合并前回归测试'
        if 'plan' in failed:
            return '上游检查或模拟合并'
    if path == 'ci.yml':
        if 'publish-fpk' in failed:
            return '正式发布或索引更新'
        if 'build-release' in failed:
            return '安装包构建'
        if failed:
            return '持续集成测试'
    return WORKFLOWS[path]


def classify(run):
    repo = (run.get('head_repository') or {}).get('full_name')
    path = run.get('path', '').removeprefix('.github/workflows/')
    if (repo != REPO or path not in WORKFLOWS or run.get('conclusion') not in (FAILURES | {'success'})
            or run.get('event') in ('pull_request', 'pull_request_target')):
        return None
    if path != 'release.yml' and run.get('head_branch') != 'main':
        return None
    return path


def jobs(run_id, attempt):
    url = f'https://api.github.com/repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100'
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN']})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return {j['name']:j['conclusion'] for j in json.load(resp)['jobs']}
    except (OSError, ValueError, KeyError):
        return {}


def published(sha):
    url = f'https://api.github.com/repos/{REPO}/releases?per_page=20'
    req = urllib.request.Request(url, headers={'Authorization':'Bearer '+os.environ['GH_TOKEN']})
    with urllib.request.urlopen(req,timeout=12) as resp:
        return any(r['target_commitish']==sha and not r['draft'] and not r['prerelease']
                   and r['tag_name'].startswith('fnmusic-ext-') and r['assets'] for r in json.load(resp))


def successes(path, run, outcomes):
    passed={k for k,v in outcomes.items() if v=='success'}
    if path=='upstream.yml':
        if 'promote' in passed:
            yield '自动合并'
    elif path=='ci.yml':
        tests=[v for k,v in outcomes.items() if k=='test' or k.startswith('test (')]
        if tests and all(v=='success' for v in tests):
            yield '持续集成测试'
        if 'publish-fpk' in passed and published(run['head_sha']):
            yield '正式发布'
    elif path=='release.yml' and 'release' in passed:
        yield '正式发布'


def deliver(stage, run_id, attempt, test, success=False):
    cfg = os.environ['ALERT_CONFIG']
    if not re.fullmatch('[0-9a-f]{48}:[0-9a-f]{64}', cfg):
        raise SystemExit('Alert configuration unavailable')
    topic, key = cfg.split(':')
    print('::add-mask::' + topic, flush=True)
    print('::add-mask::' + key, flush=True)
    title = 'fnMusic 扩展 · ' + ('提醒测试' if test else '工作流成功' if success else '自动更新失败')
    suffix = ('通过' if '测试' in stage else '成功') if success else '失败'
    message = ('模拟' if test else '') + stage + suffix + '。' + ('本次仅测试提醒，未执行发布。' if test else '请点击查看 GitHub 运行记录。')
    link = f'https://github.com/{REPO}/actions/runs/{run_id}/attempts/{attempt}'
    signed = '\n'.join((title, message, link)).encode()
    mac = hmac.new(bytes.fromhex(key), signed, hashlib.sha256).hexdigest()
    body = dict(topic=topic, title=title, message=message, click=link + '#sig-' + mac,
                priority=3 if test else 2 if success else 4, tags=['test_tube' if test else 'white_check_mark' if success else 'warning'])
    req = urllib.request.Request('https://ntfy.sh/', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    for delay in (0, 3, 10):
        time.sleep(delay)
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                ack = json.load(resp)
                if resp.status == 200 and ack.get('event') == 'message' and ack.get('topic') == topic:
                    print('ntfy accepted', stage, run_id, attempt)
                    return
        except (OSError, ValueError):
            pass
    raise SystemExit('ntfy delivery failed')


def main():
    with open(os.environ['GITHUB_EVENT_PATH']) as f:
        event = json.load(f)
    if os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch':
        stage = {'merge': '自动合并', 'test': '回归测试', 'publish': '正式发布'}[event['inputs']['stage']]
        deliver(stage, int(os.environ['GITHUB_RUN_ID']), int(os.environ['GITHUB_RUN_ATTEMPT']), True, event['inputs'].get('result')=='success')
        return
    run = event['workflow_run']
    path = classify(run)
    if path:
        rid, attempt = int(run['id']), int(run['run_attempt'])
        outcomes=jobs(rid,attempt)
        if run['conclusion'] in FAILURES:
            deliver(phase(path,{k for k,v in outcomes.items() if v in FAILURES}),rid,attempt,False)
        else:
            if not outcomes:
                raise SystemExit('Cannot determine completed jobs')
            for stage in successes(path,run,outcomes):
                deliver(stage,rid,attempt,False,True)


if __name__ == '__main__':
    main()
