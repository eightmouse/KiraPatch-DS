using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using PKHeX.Core;

namespace KiraPatch.Validation;

// Read-only: loads a Gen 4 save with PKHeX.Core and runs its legality analysis
// on every Pokemon in the party and the boxes. Nothing is repaired or written.
public static class Runner
{
    public static string Check(string requestPath)
    {
        using var request = JsonDocument.Parse(File.ReadAllBytes(requestPath));
        var root = request.RootElement;
        if (root.GetProperty("schema_version").GetInt32() != 1)
            throw new InvalidDataException("Unsupported request schema.");
        string savePath = root.GetProperty("save").GetString()!;
        byte[] data = File.ReadAllBytes(savePath);
        var sav = SaveUtil.GetSaveFile(new Memory<byte>(data), savePath)
            ?? throw new InvalidDataException("PKHeX could not read the save.");
        if (sav is not SAV4)
            throw new InvalidDataException($"Not a Gen 4 save ({sav.GetType().Name}).");

        var results = new List<object>();
        void Add(PKM pk, string where, StorageSlotType slot)
        {
            if (pk.Species == 0)
                return;
            var analysis = new LegalityAnalysis(pk, slot);
            var checks = new List<object>();
            foreach (var check in analysis.Results)
                checks.Add(new { valid = check.Valid, severity = check.Judgement.ToString(),
                    identifier = check.Identifier.ToString(), code = check.Result.ToString() });
            var enc = analysis.EncounterMatch;
            results.Add(new {
                where, species = pk.Species, level = pk.CurrentLevel, pid = $"0x{pk.PID:X8}",
                is_shiny = pk.IsShiny, nature = pk.Nature.ToString(),
                ivs = new[] { pk.IV_HP, pk.IV_ATK, pk.IV_DEF, pk.IV_SPE, pk.IV_SPA, pk.IV_SPD },
                version = pk.Version.ToString(), met_location = pk.MetLocation, met_level = pk.MetLevel,
                met_date = pk.MetDate?.ToString("yyyy-MM-dd"), ball = pk.Ball, own_trainer = pk.ID32 == sav.ID32,
                fateful = pk.FatefulEncounter, is_egg = pk.IsEgg,
                parsed = analysis.Parsed, valid = analysis.Valid,
                encounter_type = enc.GetType().Name, encounter = enc.LongName,
                pidiv = analysis.Info.PIDIV.Type.ToString(),
                checks, report = analysis.Report("en", true),
            });
        }
        for (int i = 0; i < sav.PartyCount; i++)
            Add(sav.GetPartySlotAtIndex(i), $"party {i + 1}", StorageSlotType.Party);
        for (int box = 0; box < sav.BoxCount; box++)
            for (int i = 0; i < sav.BoxSlotCount; i++)
                Add(sav.GetBoxSlotAtIndex(box, i), $"box {box + 1} slot {i + 1}", StorageSlotType.Box);

        var assembly = typeof(PK4).Assembly;
        return JsonSerializer.Serialize(new {
            schema_version = 1, engine_version = assembly.GetName().Version!.ToString(),
            engine_sha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(assembly.Location))).ToLowerInvariant(),
            save_sha256 = Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant(),
            save_type = sav.GetType().Name, game = sav.Version.ToString(),
            results,
        });
    }
}
