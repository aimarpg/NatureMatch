import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "org.naturematch.checkin"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.naturematch.checkin"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"

        // NatureMatch API base URL, fixed at build time. Put the real HTTPS address (for example
        // the Tailscale Serve name, https://<machine>.<tailnet>.ts.net) in android/local.properties
        // as naturematch.apiUrl=...; local.properties is git-ignored, so it stays out of git.
        val local = Properties().apply {
            rootProject.file("local.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) }
        }
        val apiUrl = local.getProperty("naturematch.apiUrl") ?: "https://naturematch-api.example.ts.net"
        buildConfigField("String", "API_URL", "\"${apiUrl.trimEnd('/')}\"")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    // The app bundles the web's simulated demo file (demo-data.json) unchanged: one source for both.
    sourceSets {
        getByName("main") {
            assets.srcDir("../../src/naturematch/web/static/demo")
        }
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    testImplementation("junit:junit:4.13.2")
    // Real org.json for local unit tests (Android's copy is only a stub off-device).
    testImplementation("org.json:json:20240303")
}
