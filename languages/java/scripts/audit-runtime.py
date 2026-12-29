#!/usr/bin/env python3
"""Check exact packaged Spring Boot runtime dependencies against the OSV public API.
Call after mvn package. No KRA network access. Requires Python 3.10+.
"""
import argparse
import json
import pathlib
import urllib.request
import zipfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("jar", type=pathlib.Path, help="Repackaged executable JAR")
parser.add_argument("--maven-repo", type=pathlib.Path, default=pathlib.Path.home()/".m2"/"repository")
args = parser.parse_args()
with zipfile.ZipFile(args.jar) as archive:
    jars = [member.split("/")[-1] for member in archive.namelist()
            if member.startswith("BOOT-INF/lib/") and member.endswith(".jar")]
if not jars:
    raise RuntimeError("Packaged BOOT-INF/lib dependencies not found")
queries = []
for jar in jars:
    matches = list(args.maven_repo.rglob(jar))
    if not matches and jar.startswith("spring-boot-jarmode-tools-"):
        # Embedded by Spring Boot's packaging plugin rather than app dependencies.
        queries.append({"version": jar.removeprefix("spring-boot-jarmode-tools-").removesuffix(".jar"),
                        "package": {"name": "org.springframework.boot:spring-boot-jarmode-tools",
                                    "ecosystem": "Maven"}})
        continue
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one Maven artifact for {jar}, found {len(matches)}")
    parts = matches[0].relative_to(args.maven_repo).parts
    queries.append({"version": parts[-2], "package": {
        "name": ".".join(parts[:-3]) + ":" + parts[-3], "ecosystem": "Maven"}})
request = urllib.request.Request("https://api.osv.dev/v1/querybatch",
                                data=json.dumps({"queries": queries}).encode(),
                                headers={"Content-Type": "application/json"})
with urllib.request.urlopen(request, timeout=60) as response:
    results = json.load(response)["results"]
if len(results) != len(queries):
    raise RuntimeError("OSV query count mismatch")
rows = [{"package": q["package"]["name"], "version": q["version"],
         "advisory_ids": [v["id"] for v in r.get("vulns", [])]} for q, r in zip(queries, results)]
findings = {v for row in rows for v in row["advisory_ids"]}
print(json.dumps({"runtime_packages": len(rows), "unique_advisories": len(findings),
                  "results": rows}, indent=2))
raise SystemExit(1 if findings else 0)
