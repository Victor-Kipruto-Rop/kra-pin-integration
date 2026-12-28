# Java runtime dependency audit — 2026-12-28

Compared executable JARs before and after migrating Spring Boot 3.3.5 to 4.2.1. Each nested runtime JAR was mapped to its Maven coordinate/version using the resolved local Maven repository, then queried against the public OSV API. Advisory IDs are version matches, not proof that a specific exploit is reachable. No KRA endpoints were called.

Spring Boot 3.5 OSS support has ended; [Spring recommends Boot 4](https://spring.io/blog/2026/06/25/spring-boot-3-5-16-available-now/). Migration follows the [Boot 4 migration guide](https://github.com/spring-projects/spring-boot/wiki/Spring-Boot-4.0-Migration-Guide), including Jackson 3, MVC starter and error property names. Boot 4.2.1 was resolved from Maven Central and tested, not simply accepted as a major dependency bump.

| Earlier runtime package | Version | OSV advisory IDs (version match) |
|---|---|---|
| org.springframework.boot:spring-boot | 3.3.5 | GHSA-rc42-6c7j-7h5r, GHSA-wwpq-f5c3-7hvx |
| org.springframework.boot:spring-boot-autoconfigure | 3.3.5 | GHSA-ggg2-9786-hwc8, GHSA-qrf8-rpgm-gx6r |
| ch.qos.logback:logback-core | 1.5.11 | GHSA-25qh-j22f-pwp8, GHSA-6v67-2wr5-gvf4, GHSA-jhq6-gfmj-v8fx, GHSA-p47f-322f-whfh, GHSA-pr98-23f8-jwxv, GHSA-qqpg-mvqg-649v |
| org.apache.logging.log4j:log4j-api | 2.23.1 | GHSA-qv9r-c865-cp47 |
| com.fasterxml.jackson.core:jackson-databind | 2.17.2 | GHSA-3pjw-73gf-8qr5, GHSA-5gvw-p9qm-jgwh, GHSA-5jmj-h7xm-6q6v, GHSA-cxp5-3px4-pw24, GHSA-gx83-3vf8-gh7j, GHSA-hgj6-7826-r7m5, GHSA-j3rv-43j4-c7qm, GHSA-q4xh-88c3-wmh7, GHSA-rmj7-2vxq-3g9f, GHSA-vvgp-rfg2-7rr6, GHSA-wjgm-6hv5-3cvf, GHSA-wv8q-qhhj-9h54 |
| com.fasterxml.jackson.core:jackson-core | 2.17.2 | GHSA-72hv-8253-57qq, GHSA-7hhh-6rmp-j9qf, GHSA-p6pp-m3f8-5c89, GHSA-r7wm-3cxj-wff9 |
| org.apache.tomcat.embed:tomcat-embed-core | 10.1.31 | GHSA-23hv-mwm6-g8jf, GHSA-25xr-qj8w-c4vf, GHSA-27hp-xhwr-wr2m, GHSA-3p2h-wqq4-wf4h, GHSA-42wg-hm62-jcwg, GHSA-563x-q5rq-57qp, GHSA-5j33-cvvr-w245, GHSA-5m62-pw8w-7w9f, GHSA-5mp6-jrq3-r938, GHSA-5v3h-fjv2-54fg, GHSA-7895-gffq-w6jq, GHSA-83qj-6fr2-vhqg, GHSA-9m3c-qcxr-9x87, GHSA-9m89-8frq-c98c, GHSA-9xv2-5v5q-p794, GHSA-ff77-26x5-69cr, GHSA-fpj8-gq4v-p354, GHSA-fv25-8xcx-gqjc, GHSA-gcx9-497g-6cp6, GHSA-gqp3-2cvr-x8m3, GHSA-gx5v-xp9w-j4cg, GHSA-h2fw-rfh5-95r3, GHSA-h3gc-qfqq-6h8f, GHSA-h3x4-894j-xpx5, GHSA-h6fc-48rj-7qqh, GHSA-h792-v28v-ppgr, GHSA-hgrr-935x-pq79, GHSA-hjgg-fgrg-v37h, GHSA-mgp5-rv84-w37q, GHSA-mqg3-r7h5-24x4, GHSA-r29c-68gh-xp6x, GHSA-rv64-5gf8-9qq8, GHSA-vfww-5hm6-hx2j, GHSA-wc4r-xq3c-5cf3, GHSA-wmwf-9ccg-fff5, GHSA-wr62-c79q-cv37, GHSA-x4m4-345f-5h5g |
| org.springframework:spring-web | 6.1.14 | GHSA-549f-4rpc-3rw9, GHSA-6r3c-xf4w-jxjm |
| org.springframework:spring-beans | 6.1.14 | GHSA-96vf-qc2m-7q49 |
| org.springframework:spring-webmvc | 6.1.14 | GHSA-3chg-m5w7-qfv5, GHSA-4773-3jfm-qmx3, GHSA-6hcq-hmm3-jj3c, GHSA-6p4f-wcwh-5vvm, GHSA-72pg-x5f8-j25j, GHSA-957g-f97v-vppc, GHSA-cjpg-rgq5-fr37, GHSA-cqhh-73qg-8434, GHSA-h3qp-gqrc-q736, GHSA-mq64-j8f9-9gcj, GHSA-pc63-qcmh-9cmg, GHSA-r936-gwx5-v52f, GHSA-wg35-8jpf-2xv3, GHSA-x23c-287f-qqv5 |
| org.springframework:spring-context | 6.1.14 | GHSA-4wp7-92pw-q264 |
| org.springframework:spring-expression | 6.1.14 | GHSA-9f52-rjqv-25qv, GHSA-r5w3-xv2f-j59q, GHSA-wxpp-56q6-5pcg |
| org.springframework:spring-core | 6.1.14 | GHSA-659m-px2c-25wj, GHSA-jmp9-x22r-554x |

Earlier package: 30 JARs, 87 unique advisory IDs. Representative vendor advisories: [Spring CVE-2025-41234](https://spring.io/security/cve-2025-41234/), [Tomcat CVE-2025-24813](https://tomcat.apache.org/security-10.html); affected conditions must be evaluated independently.

Updated package: 34 JARs, zero matching OSV advisory IDs at scan time. Includes Spring Framework 7.1.1, Tomcat 11.0.30 and Jackson 3.1.9. This is not a guarantee against undisclosed issues and does not scan build/test-only dependencies, base images, or the Java runtime.

To repeat after packaging:

```sh
mvn package
python3 scripts/audit-runtime.py target/kra-pin-service-1.0.0.jar
```

The script uses runtime inventory and OSV querybatch, exits nonzero on findings or incomplete coordinate mapping, and does not contact KRA. All existing live mutation/production and unverified taxpayer response gates remain in place.

Validation on the updated executable: Maven package succeeded (17 tests, zero failures/errors/skips), the common mock catalog and legacy HTTP contract passed, invalid/false consent returned 400, and oversized request returned 413. Malformed synthetic input marker did not appear in the server log. The OSCU fixture no-default-network test and simulated 503/invalid JSON/empty 204 mutation tests passed: each scenario made one synthetic token request and one synthetic operation request, then returned outcome-unknown without retry. No real upstream requests occurred.
