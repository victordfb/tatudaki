import com.google.protobuf.gradle.id

plugins {
    `java-library`
    alias(libs.plugins.kotlin.jvm)
    alias(libs.plugins.protobuf)
}

group = "tatudaki"
version = "1.0.0"

repositories {
    mavenCentral()
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

val registrar: SourceSet by sourceSets.creating
val registryTest: SourceSet by sourceSets.creating

configurations {
    named("registryTestImplementation") { extendsFrom(configurations.testImplementation.get()) }
    named("registryTestRuntimeOnly") { extendsFrom(configurations.testRuntimeOnly.get()) }
}

kotlin {
    target.compilations.getByName("registryTest").associateWith(target.compilations.getByName("test"))
}

dependencies {
    api(libs.protobuf.java)
    api(libs.protobuf.kotlin)
    api(libs.grpc.protobuf)
    api(libs.grpc.stub)
    api(libs.grpc.kotlin.stub)
    api(libs.coroutines.core)
    compileOnly(libs.javax.annotation)

    testImplementation(platform("org.junit:junit-bom:${libs.versions.junit.get()}"))
    testImplementation(libs.junit.jupiter)
    testImplementation(libs.kotest.assertions)
    testRuntimeOnly(libs.junit.launcher)
    testImplementation(registrar.output)
    testImplementation(libs.jackson.databind)

    "registrarImplementation"(libs.jackson.databind)
    "registrarRuntimeOnly"(libs.protobuf.java)

    "registryTestImplementation"(sourceSets.main.get().output)
    "registryTestImplementation"(sourceSets.test.get().output)
    "registryTestImplementation"(libs.apicurio.protobuf.serde)
    "registryTestImplementation"(libs.kafka.clients)
    "registryTestImplementation"(libs.jackson.databind)
}

sourceSets {
    main {
        proto {
            srcDir("proto")
        }
    }
}

val protobufVersion = libs.versions.protoc.get()
val grpcVersion = libs.versions.grpc.java.get()
val grpcKotlinVersion = libs.versions.grpc.kotlin.get()

protobuf {
    protoc {
        artifact = "com.google.protobuf:protoc:$protobufVersion"
    }
    plugins {
        id("grpc") {
            artifact = "io.grpc:protoc-gen-grpc-java:$grpcVersion"
        }
        id("grpckt") {
            artifact = "io.grpc:protoc-gen-grpc-kotlin:$grpcKotlinVersion:jdk8@jar"
        }
    }
    generateProtoTasks {
        all().forEach { task ->
            task.plugins {
                id("grpc")
                id("grpckt")
            }
            task.builtins {
                id("kotlin")
                id("python")
            }
        }
    }
}

tasks.test {
    useJUnitPlatform()
}

tasks.test {
    providers.gradleProperty("regenerateGoldens").orNull?.let { systemProperty("regenerateGoldens", it) }
}

fun optionalProperty(name: String) = providers.gradleProperty(name).orNull

tasks.register<JavaExec>("registerSchemas") {
    group = "publishing"
    description = "Registers the contract schemas in the Confluent-compatible schema registry"
    classpath = registrar.runtimeClasspath
    mainClass.set("br.com.tatudaki.contracts.registry.Main")
    val protoDir = optionalProperty("protoDir")?.let { file(it) } ?: file("proto")
    inputs.dir(protoDir)
    outputs.upToDateWhen { false }
    argumentProviders.add(
        CommandLineArgumentProvider {
            buildList {
                add("--proto-dir=$protoDir")
                optionalProperty("registryUrl")?.let { add("--registry-url=$it") }
                if (optionalProperty("dryRun") == "true") add("--dry-run")
                if (optionalProperty("requireRegistry") == "true") add("--require-registry")
            }
        },
    )
}

tasks.register<Test>("registryRoundTrip") {
    group = "verification"
    description = "Round trip through a live Apicurio registry (TATUDAKI_SCHEMA_REGISTRY_URL)"
    testClassesDirs = registryTest.output.classesDirs
    classpath = registryTest.runtimeClasspath
    useJUnitPlatform()
    inputs.property("requireRegistry", providers.environmentVariable("REQUIRE_REGISTRY").orElse(""))
    outputs.upToDateWhen { false }
    systemProperty("roundtrip.dir", layout.buildDirectory.dir("roundtrip").get().asFile.path)
    providers.gradleProperty("roundtripPhase").orNull?.let { systemProperty("roundtrip.phase", it) }
    testLogging { showStandardStreams = true }
}
