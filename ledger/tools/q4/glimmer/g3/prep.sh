#!/bin/bash
# v3.0.483 G3 preparation: Maven repository for offline use, the Spring tasks, the commit harvest
G=~/glimmer; export JAVA_HOME=$G/tools/jdk21 PATH=$G/tools/maven/bin:$G/tools/jdk21/bin:$PATH MAVEN_OPTS="-Xmx1g -Dmaven.repo.local=$G/m2"
mkdir -p $G/g3/bin $G/g3/tasks; cp $G/g3src/g3.py $G/g3src/relay.py $G/g3/bin/
git -C $G/src/spring-boot-best-practice checkout -q b4e2c3250658f8e9335b7a04a9740682c821ea2b
rm -rf $G/g3/spring; python3 -I $G/g3src/build_spring.py $G/g3src $G/src/spring-boot-best-practice $G/g3/spring || { echo PREP_FAIL build; exit 1; }
cat > $G/m2settings.xml <<'E'
<settings><mirrors><mirror><id>aliyun</id><mirrorOf>central</mirrorOf><url>https://maven.aliyun.com/repository/public</url></mirror></mirrors></settings>
E
# the hidden tests and the solutions decide which artifacts are needed; common extras an agent may ask for are added
cd $G/g3/spring/s04-order-notify/solution && cp -r ../hidden/* . && nice mvn -s $G/m2settings.xml -B -q -pl spring-boot-payment -Dtest='Hidden*' -Dmaven.test.failure.ignore=true test 2>&1 | tail -40
nice mvn -s $G/m2settings.xml -B -q -pl spring-boot-payment dependency:go-offline 2>&1 | tail -3
for a in org.springframework.boot:spring-boot-starter-jdbc org.springframework.boot:spring-boot-starter-data-jdbc org.springframework.boot:spring-boot-starter-data-jpa org.springframework.boot:spring-boot-starter-validation org.springframework.boot:spring-boot-starter-webmvc-test org.springframework.boot:spring-boot-starter-jdbc-test org.springframework.boot:spring-boot-starter-data-jpa-test org.springframework.boot:spring-boot-starter-aspectj org.springframework.boot:spring-boot-starter-cache org.springframework.boot:spring-boot-starter-flyway org.springframework.boot:spring-boot-starter-actuator org.springframework.boot:spring-boot-starter-restclient org.springframework.boot:spring-boot-resttestclient org.springframework.boot:spring-boot-starter-web; do
  nice mvn -s $G/m2settings.xml -B -q dependency:get -Dartifact=$a:4.0.3 > /dev/null 2>&1 && echo "got $a" || echo "no $a"; done
nice mvn -s $G/m2settings.xml -B -q -pl spring-boot-payment -DskipTests package 2>&1 | tail -3
rm -rf $G/g3/spring/s04-order-notify; python3 -I $G/g3src/build_spring.py $G/g3src $G/src/spring-boot-best-practice $G/g3/spring
du -sh $G/m2; echo PREP_DONE
