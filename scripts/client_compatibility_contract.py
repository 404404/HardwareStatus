"""Trusted immutable Client identities used by Server-only compatibility checks.

These values are maintained on trusted 3.0, not supplied by a candidate source
or workflow dispatch input. A compatibility image is accepted only by its
fixed index digest and release metadata.
"""

CLIENT_3_0_1 = {
    "image": (
        "ghcr.io/404404/hardwarestatus-client@"
        "sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c"
    ),
    "index_digest": "sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c",
    "amd64_manifest_digest": "sha256:c4befdb1dbf21c7976a79ffa8a092614650b01030fd058bdb531975622609e8f",
    "config_id": "sha256:dd7f91327bb53dce730468002584b8eb3c748e0bc69c714db57b80577605b881",
    "version": "3.0.1",
    "revision": "f1c968be3eda7fb932197acf1e7b86d9f01bfbf9",
    "catalog_revision": "1387116c9daa723ef29c7dee6164ee27b696e147",
    "catalog_schema_version": 2,
    "catalog_sha256": "dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6",
}

# Exact production 3.2 Physical Client used during the 3.2.1 Server rollout.
CLIENT_3_2 = {
    "image": "ghcr.io/404404/hardwarestatus-client@sha256:c1dc030c7c4418412c51841737690ac5d873cbcc54f6bc377dd636f0ed0d72de",
    "index_digest": "sha256:c1dc030c7c4418412c51841737690ac5d873cbcc54f6bc377dd636f0ed0d72de",
    "amd64_manifest_digest": "sha256:fcfd122b15ee3406ed452e1c86bb0d5ae6913622221b45b3ae3e147bd0f51f2b",
    "config_id": "sha256:ae6fde6d23c5c8941b59e5739771fd98df51f7a463fec7e6ba76a6918acb6d4b",
    "version": "3.2",
    "revision": "b6171188e9a81e1110766498ec88debb6f67c2da",
    "catalog_revision": "1387116c9daa723ef29c7dee6164ee27b696e147",
    "catalog_schema_version": 2,
    "catalog_sha256": "dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6",
}
