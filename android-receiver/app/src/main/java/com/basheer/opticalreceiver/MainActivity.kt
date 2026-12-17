package com.basheer.opticalreceiver

import android.Manifest
import android.content.ContentValues
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import android.util.Size
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.Locale
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.zip.CRC32
import java.util.zip.InflaterInputStream
import java.security.MessageDigest
import android.util.Base64

class MainActivity : AppCompatActivity() {
    private lateinit var previewView: PreviewView
    private lateinit var statusText: TextView
    private lateinit var progressText: TextView
    private lateinit var progressBar: ProgressBar
    private lateinit var saveButton: Button
    private lateinit var cameraExecutor: ExecutorService
    private val scanner = BarcodeScanning.getClient(BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build())
    private val lock = Any()

    private var transferId: String? = null
    private var expectedFilename = "received-file"
    private var expectedHash: String? = null
    private var expectedTotal = 0
    private val chunks = HashMap<Int, String>()
    private var completedBytes: ByteArray? = null
    private var isComplete = false

    private val saveFileLauncher = registerForActivityResult(
        ActivityResultContracts.CreateDocument("*/*")
    ) { uri: Uri? ->
        if (uri == null) {
            setStatus("Save cancelled. Your verified file is still ready.")
            return@registerForActivityResult
        }
        writeReceivedFile(uri)
    }

    private val cameraPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) startCamera() else setStatus("Camera permission is required to scan QR frames.")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        cameraExecutor = Executors.newSingleThreadExecutor()
        buildScreen()
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            startCamera()
        } else {
            cameraPermission.launch(Manifest.permission.CAMERA)
        }
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(18, 18, 18, 18)
            setBackgroundColor(0xFF101820.toInt())
        }
        val title = TextView(this).apply {
            text = "Optical File Receiver"
            textSize = 23f
            setTextColor(0xFFFFFFFF.toInt())
            gravity = Gravity.CENTER
        }
        statusText = TextView(this).apply {
            text = "Allow camera access, then point your phone at the sender screen."
            textSize = 15f
            setTextColor(0xFFE5EDF5.toInt())
            gravity = Gravity.CENTER
            setPadding(8, 12, 8, 8)
        }
        progressText = TextView(this).apply {
            text = "Waiting for transfer manifest…"
            textSize = 14f
            setTextColor(0xFFB8C7D9.toInt())
            gravity = Gravity.CENTER
            setPadding(8, 4, 8, 8)
        }
        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
        }
        previewView = PreviewView(this).apply {
            implementationMode = PreviewView.ImplementationMode.COMPATIBLE
        }
        saveButton = Button(this).apply {
            text = "Save verified file"
            visibility = View.GONE
            setOnClickListener {
                val name = safeFilename(expectedFilename)
                saveFileLauncher.launch(name)
            }
        }
        val hint = TextView(this).apply {
            text = "Supports 1, 2, or 4 QR codes per sender image. For best reliability, start with one large QR and sender delay 0.50s. Keep every code fully visible, hold steady, and avoid glare. Multi-QR modes need a sharp, close view."
            textSize = 12f
            setTextColor(0xFF9EADBD.toInt())
            gravity = Gravity.CENTER
            setPadding(8, 8, 8, 4)
        }

        root.addView(title, LinearLayout.LayoutParams(-1, -2))
        root.addView(statusText, LinearLayout.LayoutParams(-1, -2))
        root.addView(progressText, LinearLayout.LayoutParams(-1, -2))
        root.addView(progressBar, LinearLayout.LayoutParams(-1, 8))
        root.addView(previewView, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(saveButton, LinearLayout.LayoutParams(-1, -2))
        root.addView(hint, LinearLayout.LayoutParams(-1, -2))
        setContentView(root)
    }

    private fun startCamera() {
        val providerFuture = ProcessCameraProvider.getInstance(this)
        providerFuture.addListener({
            val provider = providerFuture.get()
            val preview = Preview.Builder().build().also {
                it.setSurfaceProvider(previewView.surfaceProvider)
            }
            val analysis = ImageAnalysis.Builder()
                .setTargetResolution(Size(1280, 720))
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .build()
            analysis.setAnalyzer(cameraExecutor) { proxy ->
                val mediaImage = proxy.image
                if (mediaImage == null) {
                    proxy.close()
                } else {
                    val image = InputImage.fromMediaImage(mediaImage, proxy.imageInfo.rotationDegrees)
                    scanner.process(image)
                        .addOnSuccessListener { codes ->
                            // QR-only scanning reduces detector work. Handle every result so
                            // the optional experimental multi-lane mode still works.
                            codes.asSequence()
                                .filter { it.format == Barcode.FORMAT_QR_CODE }
                                .mapNotNull { it.rawValue }
                                .distinct()
                                .forEach { acceptPayload(it) }
                        }
                        .addOnFailureListener { /* Ignore an unreadable frame and keep scanning. */ }
                        .addOnCompleteListener { proxy.close() }
                }
            }
            try {
                provider.unbindAll()
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                setStatus("Camera ready. Point it at the sender's QR codes.")
            } catch (error: Exception) {
                setStatus("Could not start camera: ${error.localizedMessage}")
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun acceptPayload(payload: String) {
        if (payload.startsWith("{")) {
            try {
                val json = JSONObject(payload)
                if (json.optString("type") != "OPTQR-META" || json.optInt("version") != 1) return
                val id = json.getString("file_id")
                val total = json.getInt("total")
                val hash = json.getString("sha256")
                val filename = json.optString("filename", "received-file")
                if (!id.matches(Regex("[a-fA-F0-9]{12}")) || total !in 1..1_000_000 ||
                    !hash.matches(Regex("[a-fA-F0-9]{64}"))
                ) return
                synchronized(lock) {
                    if (transferId != id) {
                        transferId = id
                        expectedFilename = safeFilename(filename)
                        expectedHash = hash.lowercase(Locale.ROOT)
                        expectedTotal = total
                        chunks.clear()
                        completedBytes = null
                        isComplete = false
                    }
                }
                runOnUiThread {
                    if (!isComplete) setStatus("Receiving: ${safeFilename(filename)}")
                    updateProgress()
                }
            } catch (_: Exception) {
                // Ignore malformed manifests.
            }
            return
        }

        val fields = payload.split('|', limit = 5)
        if (fields.size != 5) return
        val index = fields[0].toIntOrNull() ?: return
        val total = fields[1].toIntOrNull() ?: return
        val id = fields[2]
        val crcText = fields[3]
        val chunk = fields[4]
        if (index < 0 || total !in 1..1_000_000 || index >= total ||
            !id.matches(Regex("[a-fA-F0-9]{12}")) ||
            !crcText.matches(Regex("[a-fA-F0-9]{8}")) ||
            !chunk.all { it.code in 0x21..0x7e }
        ) return

        val crc = CRC32().apply { update(chunk.toByteArray(Charsets.US_ASCII)) }.value
        val expectedCrc = crcText.toLongOrNull(16) ?: return
        if (crc != expectedCrc) return

        var shouldAssemble = false
        synchronized(lock) {
            if (id != transferId || total != expectedTotal || isComplete) return
            if (!chunks.containsKey(index)) chunks[index] = chunk
            shouldAssemble = chunks.size == expectedTotal
        }
        runOnUiThread { updateProgress() }
        if (shouldAssemble) assembleAndVerify()
    }

    private fun assembleAndVerify() {
        val snapshot: List<String>
        val expected: String
        synchronized(lock) {
            if (isComplete || chunks.size != expectedTotal) return
            snapshot = (0 until expectedTotal).map { chunks[it] ?: return }
            expected = expectedHash ?: return
            isComplete = true
        }
        setStatus("All frames received. Rebuilding and verifying file…")
        cameraExecutor.execute {
            try {
                val encoded = snapshot.joinToString(separator = "")
                val compressed = Base64.decode(encoded, Base64.DEFAULT)
                val output = InflaterInputStream(ByteArrayInputStream(compressed)).use { input ->
                    val buffer = ByteArray(8192)
                    val stream = ByteArrayOutputStream()
                    while (true) {
                        val count = input.read(buffer)
                        if (count < 0) break
                        stream.write(buffer, 0, count)
                        if (stream.size() > MAX_OUTPUT_BYTES) {
                            throw IllegalArgumentException("File exceeds the 512 MiB safety limit.")
                        }
                    }
                    stream.toByteArray()
                }
                val actual = MessageDigest.getInstance("SHA-256").digest(output)
                    .joinToString("") { "%02x".format(it) }
                if (!actual.equals(expected, ignoreCase = true)) {
                    throw IllegalStateException("SHA-256 verification failed. Do not save this file.")
                }
                synchronized(lock) { completedBytes = output }
                runOnUiThread {
                    progressBar.progress = 100
                    progressText.text = "100% • ${output.size.toLong().formatBytes()} • SHA-256 verified"
                    setStatus("Transfer complete. File integrity verified.")
                    saveButton.visibility = View.VISIBLE
                }
            } catch (error: Exception) {
                synchronized(lock) { isComplete = false }
                runOnUiThread {
                    setStatus("Could not rebuild file: ${error.localizedMessage}")
                }
            }
        }
    }

    private fun updateProgress() {
        val received: Int
        val total: Int
        synchronized(lock) {
            received = chunks.size
            total = expectedTotal
        }
        if (total > 0) {
            val percent = (received * 100 / total).coerceAtMost(100)
            progressBar.progress = percent
            progressText.text = "$received / $total frames • $percent%"
        }
    }

    private fun writeReceivedFile(uri: Uri) {
        val bytes = synchronized(lock) { completedBytes } ?: return
        try {
            contentResolver.openOutputStream(uri, "w")?.use { it.write(bytes) }
                ?: throw IllegalStateException("Could not open the selected destination.")
            setStatus("Saved successfully. You can find the file in your selected folder.")
        } catch (error: Exception) {
            setStatus("Save failed: ${error.localizedMessage}")
        }
    }

    private fun setStatus(message: String) {
        runOnUiThread { statusText.text = message }
    }

    private fun safeFilename(value: String): String {
        val cleaned = value.substringAfterLast('/').substringAfterLast('\\')
            .replace(Regex("[^A-Za-z0-9._ -]"), "_")
            .trim().take(120)
        return cleaned.ifBlank { "received-file.bin" }
    }

    override fun onDestroy() {
        super.onDestroy()
        scanner.close()
        cameraExecutor.shutdown()
    }

    companion object {
        private const val MAX_OUTPUT_BYTES = 512L * 1024 * 1024
    }
}

private fun Long.formatBytes(): String {
    if (this < 1024) return "$this B"
    val kb = this / 1024.0
    if (kb < 1024) return "%.1f KB".format(kb)
    val mb = kb / 1024.0
    return "%.1f MB".format(mb)
}
