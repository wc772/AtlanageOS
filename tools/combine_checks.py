"""只合并互不重叠、镜像一致且串口凭证齐全的 TCG 验收报告。"""
import argparse
import json
from pathlib import Path
import shutil
import aos


def combine(target, groups):
    reports = []
    covered, logs = set(), set()
    for root in groups:
        report = json.loads((root / 'verified.json').read_text(encoding='utf8'))
        cases = set(report['passed'])
        paths = set(report['serial'])
        if (report['accelerator'] != 'tcg' or not cases or covered & cases or logs & paths
                or len(paths) != report['vm_sessions'] or len(cases) != len(report['passed'])
                or reports and report['sha256'] != reports[0]['sha256']):
            raise ValueError(f'测试重复、镜像不一致或报告无效：{root}')
        if any(Path(n).name != 'serial.log' or not (root/n).resolve().is_relative_to(root.resolve()) for n in paths):
            raise ValueError(f'串口路径无效：{root}')
        if sum((root/n).read_bytes().count(b'AOS:EFI_ENTRY') for n in paths) != report['efi_entries']:
            raise ValueError(f'串口记录不完整：{root}')
        covered.update(cases)
        logs.update(paths)
        reports.append(report)
    if covered != set(aos.CASES):
        raise ValueError(f'场景差异：{covered ^ set(aos.CASES)}')
    target.mkdir()
    for root, report in zip(groups, reports):
        shutil.copyfile(root/'verified.json', target/(root.name+'.json'))
        for name in report['serial']:
            folder = (target/name).parent
            folder.mkdir(parents=True, exist_ok=True)
            for item in (root/name).parent.iterdir():
                if item.name in ('serial.log', 'bootstrap.json') or item.suffix == '.png':
                    shutil.copyfile(item, folder/item.name)
    result = dict(accelerator='tcg', passed=list(aos.CASES), sha256=reports[0]['sha256'],
                  serial=sorted(logs), vm_sessions=len(logs), groups=[p.name for p in groups],
                  efi_entries=sum(r['efi_entries'] for r in reports))
    (target/'verified.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    print(len(covered), 'scenarios,', len(logs), 'VMs,', result['efi_entries'], 'EFI entries')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('target', type=Path)
    cli.add_argument('groups', type=Path, nargs='+')
    args = cli.parse_args()
    combine(args.target, args.groups)
