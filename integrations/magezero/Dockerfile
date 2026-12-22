# MageZero's Pauper P1 network as a sealed Spellbench agent. Pinned: both source commits, the weights and Python packages
# by SHA-256, the base images by digest. Maven fetches XMage's libraries by version, so a rated image is pinned by its ID.

FROM maven:3.9.11-eclipse-temurin-21@sha256:6fdc855a6ed81d288ca7ca37ac6ff5e9308b612485c0801d70b25a858c83d237 AS agent
ADD https://github.com/WillWroble/mage.git#ff1dcd376725ddd15444d5fae6bce2afafe92d64 /src
WORKDIR /src
# The agent seeds XMage's random source, RandomUtil, for every game, but parts of its XMage draw past it: object IDs, the
# generator behind the IDs of tokens and abilities, and a few shuffles. Attack and block questions come in ID order and ID
# order breaks ties, so replays differed. This sends those draws through RandomUtil, as Spellbench's XMage does.
RUN sources=$(grep -rlE --include='*.java' 'UUID\.randomUUID\(\)|Collections\.shuffle\(\w+\);' Mage Mage.Common Mage.Sets | grep -v /RandomUtil.java) \
    && sed -i -E -e 's/UUID\.randomUUID\(\)/mage.util.RandomUtil.newId()/g' \
        -e 's/Collections\.shuffle\((\w+)\);/Collections.shuffle(\1, mage.util.RandomUtil.getRandom());/' $sources \
    && sed -i 's/^    public GameState() {$/&\n        gameLocalRandom.setSeed(mage.util.RandomUtil.getRandom().nextLong());/' Mage/src/main/java/mage/game/GameState.java \
    && grep -q 'gameLocalRandom.setSeed' Mage/src/main/java/mage/game/GameState.java
ENV MAVEN_OPTS=-Xmx8g
RUN mvn --batch-mode --quiet --threads 1C package -DskipTests -pl Mage.Spellbench -am
RUN mkdir -p /agent/cards && cp -r Mage.Spellbench/target/mage-spellbench.jar Mage.Spellbench/target/lib /agent/
# The card database that every game copies.
RUN cd /agent/cards && java -Xmx4g -cp "/agent/mage-spellbench.jar:/agent/lib/*" spellbench.kit.xmage.CardDb
RUN java -cp /agent/mage-spellbench.jar spellbench.kit.core.Entries mz --model MZ-Pauper-P1 > /agent/IDENTITY

FROM eclipse-temurin:21.0.9_10-jre-jammy@sha256:cc11c035bb25cc709d7b1e3f43cbff15d69e06e2dba23eec431b64627d27e705 AS java

FROM python:3.13-slim-bookworm@sha256:2325bb286ec344af3e5898cc224b5844e2707ac6e26b1632516fd3edc84a5e26
COPY requirements.txt /opt/magezero/requirements.txt
RUN python -m pip install --no-cache-dir --no-deps --only-binary :all: --require-hashes --requirement /opt/magezero/requirements.txt
COPY --from=java /opt/java/openjdk /opt/java
ADD https://github.com/WillWroble/MageZero.git#4559934d0f915a9f62bc5190afcefc73f0e347e0:src/magezero /opt/magezero/server
ADD --chmod=444 --checksum=sha256:cd1b27f56ba91843d6f76db721ac9e315064d3f714830b4999a01cd49f801e72 \
    https://huggingface.co/inkling616/MZ-Pauper-P1/resolve/7782159894264205727fce6750bba00df0d90809/model.pt.gz \
    /opt/magezero/model/model.pt.gz
COPY --from=agent /agent /opt/magezero/agent
COPY start.py /opt/magezero/start.py
# One thread, and the same instruction set on every x86-64 host, so a replay gives the same answers elsewhere.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
    ATEN_CPU_CAPABILITY=avx2 MKL_CBWR=AVX2,STRICT ONEDNN_MAX_CPU_ISA=AVX2
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["python", "/opt/magezero/start.py"]
