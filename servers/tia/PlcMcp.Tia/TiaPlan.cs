using System;
using System.Collections.Generic;
using System.Globalization;
using PlcMcp.Common.Contract;

namespace PlcMcp.Tia
{
    /// <summary>Kinds of step of a <see cref="TiaPlan"/>, one per Openness operation.</summary>
    public enum TiaStepKind
    {
        CreateProject,
        CreateStation,
        PlugModule,
        ConnectIp,
        Protect,
        CreateTagTable,
        CreateTag,
        Save,
    }

    /// <summary>One Openness call of the plan. Only the fields of its kind are set.</summary>
    public sealed class TiaStep
    {
        public TiaStep(TiaStepKind kind) => Kind = kind;

        public TiaStepKind Kind { get; }

        /// <summary>Project, station, module, tag table or tag name.</summary>
        public string Name { get; set; } = "";

        public string CatalogRef { get; set; } = "";

        /// <summary>
        /// <c>OrderNumber:&lt;article&gt;/&lt;version&gt;</c>, or null when the model gives no
        /// firmware and the newest version of the installed catalog has to be looked up.
        /// </summary>
        public string? TypeIdentifier { get; set; }

        public int Slot { get; set; }

        public int Channel { get; set; }

        public string SignalKind { get; set; } = "";

        public string Ip { get; set; } = "";
    }

    /// <summary>
    /// Deterministic translation of a project_model into the ordered list of Openness calls
    /// that creates it. It has no Openness type: it is tested without TIA Portal.
    /// </summary>
    public static class TiaPlan
    {
        public const string PlcName = "PLC_1";
        public const string StationName = "Estacion_1";
        public const string SubnetName = "PN_IE_1";
        public const string TagTableName = "Senales";

        public static IReadOnlyList<TiaStep> Build(ProjectModel model)
        {
            var plan = new List<TiaStep>
            {
                new TiaStep(TiaStepKind.CreateProject) { Name = model.ProjectName },
                new TiaStep(TiaStepKind.CreateStation)
                {
                    Name = PlcName,
                    CatalogRef = model.Controller.CatalogRef,
                    TypeIdentifier = TypeIdentifier(model.Controller.CatalogRef, model.Controller.Firmware),
                },
            };
            foreach (var module in model.Modules)
            {
                plan.Add(new TiaStep(TiaStepKind.PlugModule)
                {
                    Name = ModuleName(module),
                    CatalogRef = module.CatalogRef,
                    TypeIdentifier = TypeIdentifier(module.CatalogRef, module.Firmware),
                    Slot = module.Slot,
                    SignalKind = module.Kind,
                });
            }
            plan.Add(new TiaStep(TiaStepKind.ConnectIp) { Name = SubnetName, Ip = model.Controller.Ip });
            plan.Add(new TiaStep(TiaStepKind.Protect));
            plan.Add(new TiaStep(TiaStepKind.CreateTagTable) { Name = TagTableName });
            foreach (var tag in model.Tags)
            {
                plan.Add(new TiaStep(TiaStepKind.CreateTag)
                {
                    Name = tag.Name,
                    Slot = tag.Slot,
                    Channel = tag.Channel,
                    SignalKind = tag.Kind,
                });
            }
            plan.Add(new TiaStep(TiaStepKind.Save));
            return plan;
        }

        public static string ModuleName(ModuleSpec module) =>
            string.Format(CultureInfo.InvariantCulture, "{0}_Slot{1:00}", module.Kind, module.Slot);

        private static string? TypeIdentifier(string catalogRef, string? firmware) =>
            string.IsNullOrWhiteSpace(firmware) ? null : $"OrderNumber:{catalogRef}/{firmware}";
    }

    /// <summary>I/O address and data type of a tag on a channel of a module.</summary>
    public static class TiaAddress
    {
        /// <summary>
        /// Digital channels are bits from the start byte of the module; analog channels are
        /// words, two bytes each.
        /// </summary>
        public static string Format(string kind, int startAddress, int channel)
        {
            switch (kind)
            {
                case SignalKinds.DigitalInput:
                    return Bit("I", startAddress, channel);
                case SignalKinds.DigitalOutput:
                    return Bit("Q", startAddress, channel);
                case SignalKinds.AnalogInput:
                    return Word("IW", startAddress, channel);
                case SignalKinds.AnalogOutput:
                    return Word("QW", startAddress, channel);
                default:
                    throw new ArgumentOutOfRangeException(nameof(kind), kind, "Unknown signal kind.");
            }
        }

        public static string DataType(string kind) =>
            kind == SignalKinds.DigitalInput || kind == SignalKinds.DigitalOutput ? "Bool" : "Int";

        public static bool IsOutput(string kind) =>
            kind == SignalKinds.DigitalOutput || kind == SignalKinds.AnalogOutput;

        private static string Bit(string area, int start, int channel) =>
            string.Format(CultureInfo.InvariantCulture, "%{0}{1}.{2}", area, start + (channel / 8), channel % 8);

        private static string Word(string area, int start, int channel) =>
            string.Format(CultureInfo.InvariantCulture, "%{0}{1}", area, start + (2 * channel));
    }
}
