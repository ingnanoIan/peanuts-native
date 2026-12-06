package dev.nxnative.android;

import android.content.Context;

import java.io.File;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

/**
 * A game's edition: a dump folder that also holds program 1 (a Switch 2 Edition: Super Mario Bros. Wonder's 040015100B514001 beside 010015100B514000, at
 * updates/&lt;v&gt;/program/1/ in the console's layout, DumpLayout.programDir) plays either program from one card. The card keeps the application's title ID; the
 * switch (per application, the game page) picks program 1, which has its own profile, host (libnxhost_&lt;its ID&gt;.so) and pack (pack_android.py --program 1),
 * while the save stays the application's, as on the console (GameActivity save_id). Program 1 is offered only when this APK has its profile. A .nup holds
 * program 0 only, so its card has no switch. A dump whose game this APK does not run but whose program 1 it does gets a card of program 1 itself
 * (Pack.playableIdOf), which has no switch either: there is nothing to switch to.
 */
final class Edition {
    private Edition() {}

    private static final Map<String, String> cache = new HashMap<>();   // program 1's main.npdm path and identity → its title ID ("" when unreadable)

    /** Program 1's title ID in a dump folder (upper case, from its main.npdm), null when the dump has none */
    static String program1(File game) { return programId(game, 1); }

    /**
     * Program n's title ID in a dump folder (upper case, from its main.npdm), null when the dump has none. Assassin's Creed The Ezio Collection holds three
     * games as programs 0, 1 and 2 of one application (II, Brotherhood, Revelations): the switch picks among every program the APK has a profile for
     */
    static String programId(File game, int n) {
        File d = DumpLayout.programDir(game, n);
        if (d == null) return null;
        File npdm = new File(d, "exefs/main.npdm");
        String key = npdm.getAbsolutePath() + ":" + npdm.length() + ":" + npdm.lastModified();
        synchronized (cache) { if (cache.containsKey(key)) { String v = cache.get(key); return v.isEmpty() ? null : v; } }
        String id = "";
        try { id = Pack.programId(npdm); } catch (IOException e) { /* unreadable: no edition offered (Play reports the dump's problem) */ }
        synchronized (cache) { cache.put(key, id); }
        return id.isEmpty() ? null : id;
    }

    /** The highest program index looked for (the Ezio Collection's three games are 0-2; room for a fourth) */
    static final int MAX_PROGRAM = 3;

    /** The card's programs past 0 that it can switch to (in its dump, a profile in this APK, not the card's own title), in order */
    static java.util.List<Integer> programs(Game g) {
        java.util.List<Integer> out = new java.util.ArrayList<>();
        if (Nup.isNup(new File(g.gameDir))) return out;
        for (int n = 1; n <= MAX_PROGRAM; n++) {
            String id = programId(new File(g.gameDir), n);
            if (id != null && Profile.of(id) != null && !id.equals(g.titleId)) out.add(n);
        }
        return out;
    }

    /** The program the card's switch picks (0: the card's own game), one the dump still offers */
    static int chosen(Context c, Game g) {
        int n = selected(c, g.titleId);
        return n > 0 && programs(g).contains(n) ? n : 0;
    }

    /** Whether the card can switch: it is the game's own card (program 0), its dump has program 1 and this APK has program 1's profile */
    static boolean offered(Game g) { return !programs(g).isEmpty(); }   // any program past 0, not only 1

    /** Whether the card is program 1 itself (Pack.playableIdOf: the APK runs the Edition and not the game) */
    static boolean isProgram1(Game g) { return g.titleId.equals(program1(new File(g.gameDir))); }

    /**
     * Program 1's control folder when the card's switch is on and the dump has one (program 1's icon, version and publisher on the Home tile and the game page,
     * GameMeta.loadControl), else null: the card shows the game's own
     */
    static File control(Context c, Game g) {
        int n = isProgram1(g) ? 1 : chosen(c, g);   // the program the switch picks
        if (n == 0) return null;
        File d = DumpLayout.programDir(new File(g.gameDir), n), ctl = d == null ? null : new File(d, "control");
        return ctl != null && new File(ctl, "control.nacp").isFile() ? ctl : null;
    }

    /** The switch's state for an application: true = a program past 0 (program 1 for a Switch 2 Edition) */
    static boolean on(Context c, String appId) { return selected(c, appId) > 0; }

    static void set(Context c, String appId, boolean program1) { select(c, appId, program1 ? 1 : 0); }

    /** The program index the switch holds for an application (0 = the card's own game); the older on/off key reads as program 1 */
    static int selected(Context c, String appId) {
        android.content.SharedPreferences p = Prefs.of(c);
        String k = Prefs.gameKey("edition_program", appId);
        if (p.contains(k)) return p.getInt(k, 0);
        return p.getBoolean(Prefs.gameKey("edition_program1", appId), false) ? 1 : 0;
    }

    static void select(Context c, String appId, int n) {
        Prefs.of(c).edit().putInt(Prefs.gameKey("edition_program", appId), Math.max(0, n)).putBoolean(Prefs.gameKey("edition_program1", appId), n == 1).apply();
    }

    /**
     * The game Play starts for a card: the card itself, or with the switch on, program 1 of its dump as a game of its own (its title ID and name, the same dump
     * folder, its pack: the app's packs/&lt;program 1 ID&gt;, else &lt;program 1 ID&gt;-work/android-pack beside the dump folder, as pack_android.py writes it), null when
     * the switch is on but program 1 has no pack yet
     */
    static Game forPlay(Context c, Game g) {
        int n = chosen(c, g);   // the picked program, not only 1
        if (n == 0) return g;
        String p1 = programId(new File(g.gameDir), n);
        File game = new File(g.gameDir).getAbsoluteFile();
        File[] places = {AppStorage.pack(c, p1), new File(game.getParentFile(), p1 + "-work/android-pack")};
        for (File d : places)
            if (new File(d, "pack.tsv").isFile()) return new Game(p1, name(g, n), g.gameDir, d.getPath());
        return null;
    }

    /**
     * The switch's label on the game page: "Switch 2 Edition", or for program 1 of a Switch application that is another game of a collection (its
     * profile's name, Assassin's Creed The Ezio Collection's Brotherhood) that game's name, short of the collection's own name in brackets
     */
    static String label(Game g) { return label(g, 1); }

    static String label(Game g, int n) {
        if (n == 0) return g.name;   // program 0, the card's own game (a collection's: its menu, Assassin's Creed The Ezio Collection's trilogy menu)
        String p1 = programId(new File(g.gameDir), n);
        Profile p = p1 == null || p1.startsWith("04") ? null : Profile.of(p1);
        if (p == null) return "Switch 2 Edition";
        int k = p.name.indexOf(" (");
        return k > 0 ? p.name.substring(0, k) : p.name;
    }

    /** Program 1's name on the card: the game's with the edition */
    static String name(Game g) { return name(g, 1); }

    static String name(Game g, int n) {
        // program 1 of a Switch application that is no Switch 2 Edition (its ID keeps the 01 platform byte: Assassin's Creed The Ezio Collection's
        // Brotherhood, 0100670014482001) is another game of the collection: its profile's name
        String p1 = programId(new File(g.gameDir), n);
        Profile p = p1 == null || p1.startsWith("04") ? null : Profile.of(p1);
        if (p != null) return p.name;
        return g.name + " - Nintendo Switch 2 Edition";
    }
}
