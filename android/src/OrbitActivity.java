package kr.orbit.orca;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.URI;
import java.util.Locale;

/** Origin-only launcher. Authentication and downloads stay in the user's browser. */
public final class OrbitActivity extends Activity {
    private static final int BG=0xff101319, PANEL=0xff191e26, LINE=0xff343c49;
    private static final int ACCENT=0xff5de0b8, WHITE=0xffeef2f8, MUTED=0xffacb7c7;
    private SharedPreferences prefs;
    private EditText address;
    private TextView status;
    private Button forget, vpn;
    private boolean attempted;

    private String initialOrigin() {
        // An explicit empty preference overrides the packaged address after deletion.
        if(prefs.contains("origin"))return prefs.getString("origin","");
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(
                getAssets().open("origin.txt"),"UTF-8"))){
            String raw=reader.readLine();
            if(raw==null || reader.readLine()!=null)return "";
            String url=origin(raw);
            return url==null?"":url;
        }catch(IOException absent){return "";}
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable box(int color, int border) {
        GradientDrawable shape=new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(12));
        if(border!=0)shape.setStroke(dp(1),border);
        return shape;
    }

    private void add(LinearLayout target,View item,int margin) {
        LinearLayout.LayoutParams params=new LinearLayout.LayoutParams(-1,-2);
        params.topMargin=dp(margin);
        target.addView(item,params);
    }

    private TextView label(String value,int sp,int color,boolean bold) {
        TextView view=new TextView(this);
        view.setText(value);
        view.setTextSize(sp);
        view.setTextColor(color);
        view.setLineSpacing(dp(2),1f);
        if(bold)view.setTypeface(Typeface.DEFAULT_BOLD);
        return view;
    }

    private Button action(String title,boolean primary) {
        Button button=new Button(this);
        button.setText(title);
        button.setTextSize(15);
        button.setTypeface(Typeface.DEFAULT_BOLD);
        button.setAllCaps(false);
        button.setTextColor(primary?0xff063128:MUTED);
        button.setBackground(box(primary?ACCENT:PANEL,primary?0:LINE));
        button.setMinHeight(dp(50));
        return button;
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        attempted=state!=null && state.getBoolean("attempted");
        prefs=getSharedPreferences("orbit",MODE_PRIVATE);
        String saved=initialOrigin();
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE |
            WindowManager.LayoutParams.SOFT_INPUT_STATE_HIDDEN);

        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        scroll.setFitsSystemWindows(true);
        LinearLayout frame=new LinearLayout(this);
        frame.setOrientation(LinearLayout.VERTICAL);
        frame.setGravity(Gravity.CENTER);
        frame.setPadding(dp(20),dp(28),dp(20),dp(28));
        frame.setFocusableInTouchMode(true);
        scroll.addView(frame,new ScrollView.LayoutParams(-1,-2));
        LinearLayout content=new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        int width=getResources().getDisplayMetrics().widthPixels-dp(40);
        frame.addView(content,new LinearLayout.LayoutParams(Math.min(dp(460),width),-2));
        LinearLayout brand=new LinearLayout(this);
        brand.setGravity(Gravity.CENTER_VERTICAL);
        ImageView icon=new ImageView(this);
        icon.setImageResource(getApplicationInfo().icon);
        brand.addView(icon,new LinearLayout.LayoutParams(dp(46),dp(46)));
        brand.addView(label("  Orbit",28,WHITE,true));
        brand.addView(label("    ORCA 7",13,ACCENT,true));
        add(content,brand,0);
        add(content,label("제어 허브 연결",23,WHITE,true),27);
        add(content,label("별도 서버 불필요 · 허브 PC 실행 필요",14,MUTED,false),5);
        LinearLayout panel=new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(box(PANEL,LINE));
        panel.setPadding(dp(16),dp(18),dp(16),dp(17));
        add(content,panel,22);
        TextView title=label("허브 HTTPS 주소",14,WHITE,true);
        add(panel,title,0);
        address=new EditText(this);
        address.setId(View.generateViewId());
        title.setLabelFor(address.getId());
        address.setText(saved);
        address.setHint("https://orbit-hub.…ts.net");
        address.setHintTextColor(0xff8b96a7);
        address.setTextColor(WHITE);
        address.setTextSize(15);
        address.setSingleLine(true);
        address.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI|
            InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        address.setImeOptions(EditorInfo.IME_ACTION_GO);
        address.setBackground(box(BG,LINE));
        address.setMinHeight(dp(52));
        address.setPadding(dp(12),dp(10),dp(12),dp(10));
        address.setOnEditorActionListener(new TextView.OnEditorActionListener(){
            public boolean onEditorAction(TextView view,int actionId,KeyEvent event){
                if(actionId==EditorInfo.IME_ACTION_GO || (event!=null &&
                    event.getKeyCode()==KeyEvent.KEYCODE_ENTER && event.getAction()==KeyEvent.ACTION_DOWN)){
                    connect(); return true;
                }
                return false;
            }
        });
        add(panel,address,10);
        status=label(saved.isEmpty()?"Connect.cmd에 표시된 주소 입력":"허브 주소 자동 연결",13,MUTED,false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(panel,status,9);
        vpn=action("Tailscale 열기 · 설치",false);
        vpn.setOnClickListener(new View.OnClickListener(){public void onClick(View view){openTailscale();}});
        add(panel,vpn,14);
        Button open=action("저장 후 Orbit 열기",true);
        open.setOnClickListener(new View.OnClickListener(){public void onClick(View view){connect();}});
        add(panel,open,18);
        forget=action("저장 주소 삭제",false);
        forget.setVisibility(saved.isEmpty()?View.GONE:View.VISIBLE);
        forget.setOnClickListener(new View.OnClickListener(){
            public void onClick(View view){
                prefs.edit().putString("origin","").apply();
                address.setText("");
                forget.setVisibility(View.GONE);
                status.setTextColor(MUTED);
                status.setText("저장 주소 삭제 · 자동 연결 해제 · 재연결 시 주소 입력");
            }
        });
        add(panel,forget,9);
        add(content,label("처음 연결할 때",15,ACCENT,true),23);
        add(content,label("PC와 같은 계정 로그인 → VPN 허용 → Connected 및 허브 PC 확인 → Orbit 복귀",14,MUTED,false),8);
        add(content,label("최초 1회 · 허브 → 계산 노드 → 코드 발급\n2분 이내 기기 이름과 8자리 코드 입력",13,MUTED,false),8);
        add(content,label("브라우저에서 계산·파일·알림 관리\n뒤로 가기로 주소 변경 또는 삭제",13,MUTED,false),18);
        setContentView(scroll);
        frame.requestFocus();
    }

    @Override protected void onResume() {
        super.onResume();
        // A VPN is a hint only. It never authenticates this browser to the hub.
        if(!vpnActive()){
            attempted=false;
            vpn.setVisibility(View.VISIBLE);
            status.setTextColor(0xffffcb80);
            status.setText("VPN 미감지 · Tailscale 연결 필요\n이미 연결한 경우 아래 Orbit 열기 선택");
            return;
        }
        if(!attempted){
            status.setTextColor(MUTED);
            status.setText(address.length()>0?"VPN 감지 · Tailscale의 허브 PC 연결 확인":"PC의 Connect.cmd에 표시된 주소 입력");
        }
        if(attempted)return;
        if(address.length()>0)connect();
    }

    private boolean vpnActive(){
        try{
            ConnectivityManager manager=(ConnectivityManager)getSystemService(CONNECTIVITY_SERVICE);
            if(manager==null)return false;
            Network network=manager.getActiveNetwork();
            NetworkCapabilities caps=network==null?null:manager.getNetworkCapabilities(network);
            return caps!=null && caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
        }catch(SecurityException unavailable){return false;}
    }

    private void openTailscale(){
        attempted=false;
        try{
            startActivity(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                .setPackage("com.tailscale.ipn").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }catch(ActivityNotFoundException|SecurityException absent){
            try{
                startActivity(new Intent(Intent.ACTION_VIEW,
                    Uri.parse("https://play.google.com/store/apps/details?id=com.tailscale.ipn")));
            }catch(ActivityNotFoundException|SecurityException unavailable){
                status.setText("Google Play에서 Tailscale 설치 후 연결");
            }
        }
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("attempted",attempted);
        super.onSaveInstanceState(state);
    }

    private static String origin(String value) {
        try {
            URI uri=new URI(value.trim());
            String host=uri.getHost();
            String path=uri.getRawPath();
            if(!"https".equalsIgnoreCase(uri.getScheme()) || host==null ||
                uri.getRawUserInfo()!=null || uri.getRawQuery()!=null || uri.getRawFragment()!=null ||
                !(path.isEmpty() || "/".equals(path)) || !host.equalsIgnoreCase(uri.getRawAuthority()))return null;
            host=host.toLowerCase(Locale.ROOT);
            if(!host.matches("(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.){2}ts\\.net"))return null;
            return "https://"+host;
        } catch(Exception invalid){return null;}
    }

    private void connect(){
        String url=origin(address.getText().toString());
        status.setTextColor(0xffff8491);
        if(url==null){
            status.setText("https://기기명.네트워크명.ts.net 형식 · 계정·포트·경로·쿼리 제외");
            address.requestFocus();
            return;
        }
        InputMethodManager keyboard=(InputMethodManager)getSystemService(INPUT_METHOD_SERVICE);
        if(keyboard!=null)keyboard.hideSoftInputFromWindow(address.getWindowToken(),0);
        Intent tab=new Intent(Intent.ACTION_VIEW,Uri.parse(url+"/"));
        tab.addCategory(Intent.CATEGORY_BROWSABLE);
        Bundle extras=new Bundle();
        extras.putBinder("android.support.customtabs.extra.SESSION",null);
        extras.putInt("android.support.customtabs.extra.TOOLBAR_COLOR",PANEL);
        tab.putExtras(extras);
        try{
            attempted=true;
            startActivity(tab);
            prefs.edit().putString("origin",url).apply();
            address.setText(url);
            forget.setVisibility(View.VISIBLE);
            status.setTextColor(MUTED);
            status.setText("주소 저장 완료 · 접속 실패 시 Tailscale 및 허브 상태 확인");
        }catch(ActivityNotFoundException e){
            status.setText("HTTPS 브라우저 설치 또는 활성화 필요");
        }catch(SecurityException e){
            status.setText("브라우저 실행 제한 · 기본 브라우저 설정 확인");
        }
    }
}
