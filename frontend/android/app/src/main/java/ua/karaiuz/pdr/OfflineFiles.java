package ua.karaiuz.pdr;

import android.util.AtomicFile;
import android.util.Base64;
import android.webkit.WebResourceResponse;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;

/** The WebView sends encrypted records. This store never receives PINs or plaintext profiles. */
final class OfflineFiles {
    private static final int LIMIT = 24 * 1024 * 1024;
    private static final String HASH = "[a-f0-9]{64}";
    private static final String[] TYPES = {"png", "jpeg", "webp", "svg+xml"};
    private final File root;

    OfflineFiles(File directory, String origin) {
        String tag = Base64.encodeToString(origin.getBytes(StandardCharsets.UTF_8), Base64.URL_SAFE | Base64.NO_WRAP);
        root = new File(new File(directory, "pdr-offline-profiles-v1"), tag);
    }

    String execute(String message) throws Exception {
        if (message.length() > LIMIT) throw new IOException("Offline record too large");
        JSONObject command = new JSONObject(message);
        String operation = command.getString("operation");
        if (operation.startsWith("content-")) return content(command, operation);
        if (!root.isDirectory() && !root.mkdirs()) throw new IOException("Offline directory unavailable");
        if (operation.equals("list") || operation.equals("managed-list")) {
            JSONArray result = new JSONArray();
            String[] names = root.list((dir, name) -> name.matches(HASH + "\\.json"));
            if (names == null) throw new IOException("Offline directory unavailable");
            for (String name : names) {
                if (operation.equals("managed-list")) {
                    File candidate = new File(root, name);
                    JSONObject entry = new JSONObject(new String(new AtomicFile(candidate).readFully(), StandardCharsets.UTF_8));
                    if (!entry.has("managed")) continue;
                }
                result.put(name.substring(0, 64));
            }
            return result.toString();
        }
        String id = command.getString("id");
        if (!id.matches(HASH)) throw new IOException("Invalid profile id");
        AtomicFile file = new AtomicFile(new File(root, id + ".json"));
        JSONObject record;
        try {
            record = new JSONObject(new String(file.readFully(), StandardCharsets.UTF_8));
        } catch (FileNotFoundException missing) {
            record = new JSONObject();
        }
        if (operation.equals("read")) {
            String field = command.getString("field");
            if (!field.equals("vault") && !field.equals("outbox") && !field.equals("managed")) throw new IOException("Invalid record");
            return record.isNull(field) ? "null" : record.getJSONObject(field).toString();
        }
        if (!operation.equals("save") && !operation.equals("migrate")) throw new IOException("Invalid operation");
        if (operation.equals("migrate") && record.has("vault")) return "ok";
        for (String field : new String[]{"vault", "outbox", "managed"}) {
            if (!command.isNull(field)) record.put(field, command.getJSONObject(field));
        }
        byte[] payload = record.toString().getBytes(StandardCharsets.UTF_8);
        if (!record.has("vault") || payload.length > LIMIT) throw new IOException("Invalid offline profile");
        atomicWrite(file, payload);
        return "ok";
    }

    private static void atomicWrite(AtomicFile file, byte[] payload) throws IOException {
        FileOutputStream stream = file.startWrite();
        try {
            stream.write(payload);
            stream.getFD().sync();
            file.finishWrite(stream);
        } catch (IOException failed) {
            file.failWrite(stream);
            throw failed;
        }
    }

    private String content(JSONObject command, String operation) throws Exception {
        File media = new File(root, "media");
        if (operation.equals("content-list")) {
            JSONArray result = new JSONArray();
            String[] names = media.list((dir, name) -> name.matches(HASH + "\\.(png|jpeg|webp|svg\\+xml)"));
            if (names != null) for (String name : names) result.put(name.substring(0, 64));
            return result.toString();
        }
        String id = command.getString("id");
        if (!id.matches(HASH)) throw new IOException("Invalid content digest");
        if (operation.equals("content-pack")) {
            File packs = new File(root, "packs");
            if (!packs.isDirectory() && !packs.mkdirs()) throw new IOException("Content directory unavailable");
            atomicWrite(new AtomicFile(new File(packs, id + ".json")), command.getString("value").getBytes(StandardCharsets.UTF_8));
            return "ok";
        }
        if (!media.isDirectory() && !media.mkdirs()) throw new IOException("Media directory unavailable");
        File partial = new File(media, id + ".partial");
        if (operation.equals("content-write")) {
            int offset = command.getInt("offset");
            byte[] chunk = Base64.decode(command.getString("value"), Base64.NO_WRAP);
            if (offset < 0 || offset > LIMIT - chunk.length || chunk.length > 192 * 1024) {
                throw new IOException("Invalid media chunk");
            }
            try (RandomAccessFile file = new RandomAccessFile(partial, "rw")) {
                if (offset == 0) file.setLength(0);
                if (file.length() != offset) throw new IOException("Media chunk is out of sequence");
                file.seek(offset);
                file.write(chunk);
            }
            return "ok";
        }
        if (operation.equals("content-finish")) {
            String type = command.getString("type");
            if (!java.util.Arrays.asList(TYPES).contains(type)) throw new IOException("Invalid image type");
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            try (RandomAccessFile file = new RandomAccessFile(partial, "rw")) { file.getFD().sync(); }
            try (FileInputStream input = new FileInputStream(partial)) {
                byte[] buffer = new byte[65536];
                for (int count; (count = input.read(buffer)) != -1;) sha.update(buffer, 0, count);
            }
            StringBuilder digest = new StringBuilder();
            for (byte value : sha.digest()) digest.append(String.format("%02x", value & 0xff));
            if (!id.contentEquals(digest)) throw new IOException("Invalid media digest");
            if (!partial.renameTo(new File(media, id + "." + type))) throw new IOException("Could not save media");
            return "ok";
        }
        throw new IOException("Invalid content operation");
    }

    WebResourceResponse contentResponse(String path) {
        if (!path.matches("/offline-local/(packs|media)/" + HASH)) return null;
        String id = path.substring(path.length() - 64);
        try {
            if (path.startsWith("/offline-local/packs/")) {
                File pack = new File(new File(root, "packs"), id + ".json");
                return response("application/json", new AtomicFile(pack).openRead());
            }
            File media = new File(root, "media");
            for (String type : TYPES) {
                File image = new File(media, id + "." + type);
                if (image.isFile()) return response("image/" + type, new FileInputStream(image));
            }
        } catch (IOException missing) {
            // Respond locally even if the requested file has not been downloaded.
        }
        return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", Collections.emptyMap(), null);
    }

    private static WebResourceResponse response(String mime, FileInputStream stream) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        headers.put("X-Content-Type-Options", "nosniff");
        headers.put("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox");
        return new WebResourceResponse(mime, mime.equals("application/json") ? "UTF-8" : null, 200, "OK", headers, stream);
    }
}
