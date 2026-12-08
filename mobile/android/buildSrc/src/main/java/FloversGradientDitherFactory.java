import com.android.build.api.instrumentation.AsmClassVisitorFactory;
import com.android.build.api.instrumentation.ClassContext;
import com.android.build.api.instrumentation.ClassData;
import com.android.build.api.instrumentation.InstrumentationParameters;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/** Enable Android gradient dithering without editing installed dependencies.
 * Preserve every existing paint flag, color stop, alpha and clipping operation.
 */
public abstract class FloversGradientDitherFactory implements AsmClassVisitorFactory<InstrumentationParameters.None> {
    static boolean isGradientClass(String name) {
        return name.equals("com.BV.LinearGradient.LinearGradientView");
    }

    @Override public boolean isInstrumentable(ClassData data) {
        return isGradientClass(data.getClassName());
    }

    @Override public ClassVisitor createClassVisitor(ClassContext context, ClassVisitor next) {
        return enableDithering(next);
    }

    static ClassVisitor enableDithering(ClassVisitor next) {
        return new ClassVisitor(Opcodes.ASM9, next) {
            @Override public MethodVisitor visitMethod(int access, String name, String descriptor, String signature, String[] exceptions) {
                return new MethodVisitor(Opcodes.ASM9, super.visitMethod(access, name, descriptor, signature, exceptions)) {
                    private boolean changed;

                    @Override public void visitMethodInsn(int opcode, String owner, String name, String descriptor, boolean isInterface) {
                        if (opcode == Opcodes.INVOKESPECIAL && owner.equals("android/graphics/Paint")
                                && name.equals("<init>") && descriptor.equals("(I)V")) {
                            // Paint.DITHER_FLAG = 4. buildSrc has no Android runtime dependency.
                            super.visitInsn(Opcodes.ICONST_4);
                            super.visitInsn(Opcodes.IOR);
                            changed = true;
                        }
                        super.visitMethodInsn(opcode, owner, name, descriptor, isInterface);
                    }

                    @Override public void visitMaxs(int maxStack, int maxLocals) {
                        // The inserted OR temporarily pushes one int. Stack-map
                        // types/control flow at all original boundaries are unchanged.
                        super.visitMaxs(maxStack + (changed ? 1 : 0), maxLocals);
                    }
                };
            }
        };
    }
}
