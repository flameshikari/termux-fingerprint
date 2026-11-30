package pw.hexed.fingerprint;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.ViewTreeObserver;
import android.view.Window;
import android.view.WindowManager;
import java.lang.reflect.Method;
import de.robv.android.xposed.IXposedHookLoadPackage;
import de.robv.android.xposed.callbacks.XC_LoadPackage.LoadPackageParam;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import static de.robv.android.xposed.XposedHelpers.*;

public final class FingerprintModule implements IXposedHookLoadPackage {
    private static final String TAG = "TermuxFingerprint";
    private static final String TARGET = "com.termux.api";

    @Override public void handleLoadPackage(LoadPackageParam app) {
        if (Build.VERSION.SDK_INT != 34 || !TARGET.equals(app.packageName)
                || !TARGET.equals(app.processName)) return;
        try {
            install(app.classLoader);
        } catch (LinkageError | RuntimeException e) {
            Log.e(TAG, "Could not install fingerprint hook", e);
        }
    }

    private static void install(ClassLoader loader) {
        Class<?> api = findClass("com.termux.api.apis.FingerprintAPI", loader);
        Class<?> activityClass = findClass(api.getName() + "$FingerprintActivity", loader);
        Class<?> resultClass = findClass(api.getName() + "$FingerprintResult", loader);
        Method start = findMethodExact(activityClass, "handleFingerprint");
        Method report = findMethodExact(api, "postFingerprintResult", Context.class, Intent.class, resultClass);
        Handler main = new Handler(Looper.getMainLooper());

        XposedBridge.hookMethod(start, new XC_MethodHook() {
            @Override protected void beforeHookedMethod(MethodHookParam p) {
                Activity activity = (Activity) p.thisObject;
                Window window = activity.getWindow();
                window.clearFlags(WindowManager.LayoutParams.FLAG_TRANSLUCENT_STATUS);
                window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
                window.setStatusBarContrastEnforced(false);
                window.setStatusBarColor(Color.TRANSPARENT);
                View decor = window.getDecorView();
                if (decor.hasWindowFocus()) return;

                class PendingPrompt implements ViewTreeObserver.OnWindowFocusChangeListener, Runnable {
                    boolean done;

                    boolean claim() {
                        if (done) return false;
                        done = true;
                        main.removeCallbacks(this);
                        decor.getViewTreeObserver().removeOnWindowFocusChangeListener(this);
                        return true;
                    }

                    void fail(String error) {
                        try {
                            Object result = newInstance(resultClass);
                            setObjectField(result, "authResult", "AUTH_RESULT_FAILURE");
                            @SuppressWarnings("unchecked")
                            java.util.List<String> errors = (java.util.List<String>) getObjectField(result, "errors");
                            errors.add(error);
                            report.invoke(null, activity, activity.getIntent(), result);
                        } catch (ReflectiveOperationException | RuntimeException e) {
                            Log.e(TAG, "Could not return fingerprint failure", e);
                        }
                    }

                    @Override public void onWindowFocusChanged(boolean focused) {
                        if (!focused || activity.isFinishing() || activity.isDestroyed() || !claim()) return;
                        try {
                            XposedBridge.invokeOriginalMethod(start, activity, new Object[0]);
                            Log.i(TAG, "Started fingerprint request after window focus");
                        } catch (Throwable error) {
                            Log.e(TAG, "Could not start fingerprint prompt", error);
                            fail("ERROR_UNABLE_TO_PROCESS");
                        }
                    }

                    @Override public void run() {
                        if (claim()) {
                            Log.i(TAG, "Fingerprint activity did not receive focus");
                            fail("ERROR_TIMEOUT");
                        }
                    }
                }
                PendingPrompt prompt = new PendingPrompt();
                decor.getViewTreeObserver().addOnWindowFocusChangeListener(prompt);
                main.postDelayed(prompt, 3000);
                p.setResult(null);
            }
        });
    }
}
