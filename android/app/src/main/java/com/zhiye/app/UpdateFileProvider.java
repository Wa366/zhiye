package com.zhiye.app;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Locale;

/** 只读提供已下载到 filesDir/data/updates 的 APK，供系统安装器读取。 */
public class UpdateFileProvider extends ContentProvider {
    private static final String UPDATE_DIR = "updates";
    private static final String MIME_APK = "application/vnd.android.package-archive";
    private static final String[] DEFAULT_PROJECTION = {
            OpenableColumns.DISPLAY_NAME,
            OpenableColumns.SIZE,
    };

    @Override
    public boolean onCreate() {
        return true;
    }

    private File resolveFile(Uri uri) throws FileNotFoundException {
        Context context = getContext();
        if (context == null) {
            throw new FileNotFoundException("没有可用的上下文");
        }
        String expectedAuthority = context.getPackageName() + ".updatefiles";
        if (uri == null || !expectedAuthority.equals(uri.getAuthority())) {
            throw new FileNotFoundException("无效的更新文件地址");
        }
        String name = uri.getLastPathSegment();
        if (name == null || name.isEmpty() || name.contains("/") || name.contains("\\")
                || name.contains("..") || !name.toLowerCase(Locale.ROOT).endsWith(".apk")) {
            throw new FileNotFoundException("无效的更新文件名");
        }
        File updatesDir = new File(new File(context.getFilesDir(), "data"), UPDATE_DIR);
        File file = new File(updatesDir, name);
        try {
            File canonicalDir = updatesDir.getCanonicalFile();
            File canonicalFile = file.getCanonicalFile();
            if (!canonicalDir.equals(canonicalFile.getParentFile())) {
                throw new FileNotFoundException("更新文件不在允许的目录内");
            }
        } catch (IOException error) {
            throw new FileNotFoundException("无法解析更新文件地址");
        }
        if (!file.isFile()) {
            throw new FileNotFoundException("更新文件不存在");
        }
        return file;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs,
                        String sortOrder) {
        File file;
        try {
            file = resolveFile(uri);
        } catch (FileNotFoundException error) {
            return null;
        }
        MatrixCursor cursor = new MatrixCursor(DEFAULT_PROJECTION);
        cursor.addRow(new Object[]{file.getName(), file.length()});
        return cursor;
    }

    @Override
    public String getType(Uri uri) {
        return MIME_APK;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File file = resolveFile(uri);
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("只读更新文件");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("只读更新文件");
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("只读更新文件");
    }
}
