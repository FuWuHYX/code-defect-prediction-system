import os
import yaml

def load_projects(path):
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not data or "projects" not in data:
        return []
    return data["projects"]

def main(file_a, file_b):
    proj_a = load_projects(file_a)
    proj_b = load_projects(file_b)

    map_a = {p["url"]: p for p in proj_a}
    map_b = {p["url"]: p for p in proj_b}

    set_a = set(map_a.keys())
    set_b = set(map_b.keys())

    common = set_a & set_b
    only_a = set_a - set_b
    only_b = set_b - set_a

    print(f"【重复仓库数量】{len(common)}")
    for url in sorted(common):
        print(f"  - {url}")

    print(f"\n【仅文件A】{len(only_a)}")
    print(f"【仅文件B】{len(only_b)}")

    merged = []
    all_urls = sorted(set_a | set_b)
    for url in all_urls:
        if url in map_b:
            merged.append(map_b[url])
        else:
            merged.append(map_a[url])

    out_path = r"E:\software-projects\code-defect-prediction-system\code-defect-engine\data\projects.crawled.spring.yaml"
    out = {"projects": merged}
    with open(out_path, "w", encoding="utf-8") as f:
        yaml.dump(out, f, sort_keys=False, allow_unicode=True)
    print(f"\n✅ 已输出合并去重文件: {out_path}")

if __name__ == "__main__":
    print("当前工作目录：", os.getcwd())
    file1 = r"E:\software-projects\code-defect-prediction-system\code-defect-engine\data\projects.crawled.spring0.yaml"
    file2 = r"E:\software-projects\code-defect-prediction-system\code-defect-engine\data\projects.crawled.spring1.yaml"
    main(file1, file2)



