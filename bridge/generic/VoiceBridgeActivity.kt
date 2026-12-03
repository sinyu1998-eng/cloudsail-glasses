package com.cloudsail.glassesbridge

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.widget.Button
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * 通用 AI 眼镜的手机桥接参考实现（最小骨架）。
 * 眼镜通过蓝牙把麦克风给手机 → 手机用系统 ASR 转文字 → 调 CloudSail 后端。
 * 只发文字，不上传原始音频；所有任务仍需二次确认。
 *
 * AndroidManifest.xml 需要：
 *   <uses-permission android:name="android.permission.RECORD_AUDIO" />
 *   <uses-permission android:name="android.permission.INTERNET" />
 */
class VoiceBridgeActivity : AppCompatActivity() {

    private lateinit var status: TextView
    private lateinit var planButton: Button
    private lateinit var confirmButton: Button
    private var recognizer: SpeechRecognizer? = null
    private var planId: String? = null
    private var apiBase = "http://192.168.0.49:8000" // 改成电脑局域网 IP
    private var voiceToken = "" // 与后端 VOICE_API_TOKEN 一致；没设置就留空

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_voice_bridge)
        status = findViewById(R.id.status)
        planButton = findViewById(R.id.planButton)
        confirmButton = findViewById(R.id.confirmButton)

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED
        ) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.RECORD_AUDIO), 1)
        }

        planButton.setOnClickListener { startListening() }
        confirmButton.setOnClickListener {
            planId?.let { id ->
                status.text = "执行中…"
                post("/api/agent/execute", "{\"planId\":\"$id\",\"confirm\":true}") { ok, body ->
                    runOnUiThread {
                        status.text = if (ok) body else "失败：$body"
                        planId = null
                    }
                }
            }
        }
    }

    private fun startListening() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            status.text = "本机无可用语音识别"
            return
        }
        recognizer?.destroy()
        recognizer = SpeechRecognizer.createSpeechRecognizer(this)
        recognizer?.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) { status.text = "请说话…" }
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() { status.text = "识别中…" }
            override fun onError(error: Int) { status.text = "识别失败：$error" }
            override fun onResults(results: Bundle?) {
                val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull().orEmpty()
                if (text.isEmpty()) return
                status.text = "听到的：$text\n解析中…"
                post("/api/agent/plan", "{\"text\":\"$text\",\"source\":\"generic\"}") { ok, body ->
                    runOnUiThread {
                        if (ok) {
                            planId = Regex("\"planId\":\"([^\"]+)\"").find(body)?.groupValues?.get(1)
                            status.text = body // 显示确认语；点“确认执行”才会真正执行
                        } else status.text = "失败：$body"
                    }
                }
            }
            override fun onPartialResults(partialResults: Bundle?) {}
            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")
        }
        recognizer?.startListening(intent)
    }

    private fun post(path: String, json: String, cb: (Boolean, String) -> Unit) {
        thread {
            var conn: HttpURLConnection? = null
            try {
                conn = URL(apiBase + path).openConnection() as HttpURLConnection
                conn.requestMethod = "POST"
                conn.connectTimeout = 8000
                conn.readTimeout = 20000
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                if (voiceToken.isNotEmpty()) conn.setRequestProperty("X-Voice-Token", voiceToken)
                conn.doOutput = true
                val os: OutputStream = conn.outputStream
                os.write(json.toByteArray(Charsets.UTF_8))
                os.flush(); os.close()
                val body = conn.inputStream.bufferedReader(Charsets.UTF_8).readText()
                cb(conn.responseCode in 200..299, body)
            } catch (e: Exception) {
                cb(false, e.message ?: "网络错误")
            } finally {
                conn?.disconnect()
            }
        }
    }

    override fun onDestroy() {
        recognizer?.destroy()
        super.onDestroy()
    }
}
